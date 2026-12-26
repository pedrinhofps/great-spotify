"""Vínculo por conta confirmado no inspector, independente da arte GSMTC."""
import asyncio
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest

from gi.repository import Gio
from great_spotify.mpris_state import MediaState, Playback, SPOTIFY, Track
from great_spotify.playlist_options import PlaylistOptions
from great_spotify.spotify_models import HttpResult
from great_spotify.spotify_playlists import PLAY, SpotifyPlaylists
from great_spotify.windows_identity import LocalIdentity, READ_PLAYER, candidate, matches


class Fixture:
    def __init__(self, root):
        self.session = SimpleNamespace(generation=1, tokens=SimpleNamespace(scopes=READ_PLAYER),
            config=SimpleNamespace(client_id="a"*32), file=SimpleNamespace(path=root/"connection.json"))
        self.library = SimpleNamespace(account={"id": "test"}, request_account=lambda: None)
        self.media = SimpleNamespace(target_generation=1, available=True, owner_for=lambda _: "gsm",
            state=MediaState(player=SPOTIFY, playback=Playback.PLAYING,
            track=Track(title="Lua", artist="Exemplo", duration_us=90000000)), position_us=lambda: 5000000)
        self.device = dict(id="pc1", type="Computer", name="PC", is_active=True,
            supports_volume=True, volume_percent=20, is_restricted=False, is_private_session=False)
        self.item = dict(id="a"*22, uri="spotify:track:"+"a"*22, type="track", name="Lua",
            artists=[{"name":"Exemplo"}], duration_ms=90000, is_local=False)
        self.state = dict(device=self.device, item=self.item, currently_playing_type="track",
                          is_playing=True, progress_ms=5000)
        self.listing = dict(devices=[self.device])
        self.responses = []

    def request(self, method, path, done, **kwargs):
        reply = HttpResult(data=self.listing if path.endswith("/devices") else self.state)
        self.responses.append(lambda: done(reply))

    def link(self):
        return LocalIdentity(self, self.media, self.library, hostname="PC")

    def flush(self):
        while self.responses:
            self.responses.pop(0)()


class Identity(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.f = Fixture(Path(tmp.name))
        self.link = self.f.link()
        self.addCleanup(self.link.close)

    def refresh(self):
        self.link.sync(True, force=True)
        self.link.timer.cancel()
        self.link._refresh()
        self.f.flush()

    def bind(self):
        self.refresh()
        self.assertFalse(self.link.confirm("old", 1))
        self.assertTrue(self.link.confirm(self.link.ticket, 1))
        self.refresh()
        self.assertIsNotNone(self.link())

    async def test_pair_restart_change(self):
        self.bind()
        self.link.close()
        self.link = self.f.link()
        self.addCleanup(self.link.close)
        self.refresh()
        self.assertTrue(self.link())
        self.f.library.account["id"] = "other"
        self.assertFalse(self.link())
        self.refresh()
        self.assertFalse(self.link())
        self.f.library.account["id"] = "test"
        self.f.device["id"] = "replacement"
        self.refresh()
        self.assertFalse(self.link())

    async def test_reject_ambiguity(self):
        f = self.f
        for field, value in [("type", "TV"), ("type", "Smartphone"), ("name", "other"),
                             ("is_active", False), ("is_restricted", True), ("is_private_session", True)]:
            self.assertFalse(candidate(dict(devices=[dict(f.device, **{field:value})]), "PC"))
        for name, active in [("PC", False), ("other", True)]:
            f.listing["devices"] = [f.device, dict(f.device, id="two", name=name, is_active=active)]
            self.assertFalse(candidate(f.listing, "PC"))

    async def test_inactive_nullable_id_does_not_hide_the_only_pc(self):
        other = dict(self.f.device, id=None, name="Outra sala", is_active=False)
        def resolve(**changes):
            return candidate(dict(devices=[self.f.device, dict(other, **changes)]), "PC")
        self.assertEqual(resolve().identity, "pc1")
        for change in (dict(name="pc"), dict(name=""), dict(is_active=True), dict(is_active=None),
                       dict(id="pc1"), dict(id=""), dict(name=" PC ")):
            self.assertIsNone(resolve(**change))
        self.assertIsNone(candidate(dict(devices=[dict(self.f.device, id=None)]), "PC"))
        self.assertIsNone(candidate(dict(devices=[dict(self.f.device, name="computador-loca")]),
                                    "computador-local-1"))

    async def test_cover_is_not_an_identity_and_unicode_is_canonical(self):
        f = self.f
        f.item["name"] = " Ce\u0301u "
        f.media.state = replace(f.media.state, track=replace(f.media.state.track, title="Céu"))
        self.refresh()
        self.assertFalse(self.link.confirm(self.link.ticket, True))
        self.bind()
        bound = self.link()
        f.media.state = replace(f.media.state, track=replace(f.media.state.track, art_url="gsmtc://new"))
        self.link.sync(True)
        self.assertIs(self.link(), bound)
        f.media.state = replace(f.media.state, track=replace(f.media.state.track, title="Ceu"))
        self.assertIsNone(self.link())
        self.refresh()
        self.assertIn("título", self.link.status()["message"])
        self.assertNotIn("Ceu", str(self.link.status()))

    async def test_diagnostic_excludes_user_data_and_clears_on_recovery(self):
        self.assertIn("user-library-read", self.link.diagnostic())
        self.f.session.tokens.scopes = frozenset()
        self.assertLessEqual(len(self.link.diagnostic()), 200)
        self.assertIn("permissão", self.link.status()["message"])
        self.link.observe_result("GET", "/playlists/private-id", 403, "private-message")
        self.assertEqual(self.link.diagnostic(), "Catálogo · HTTP 403 · falha na solicitação.")
        self.link.observe_result("GET", "/me/player", 200, "")
        self.assertIn("403", self.link.diagnostic())
        self.link.observe_result("GET", "/playlists/private-id", 200, "")
        self.assertNotIn("403", self.link.diagnostic())
        self.link.observe_result("PUT", "/me/library", 429, "quota_exceeded")
        self.assertIn("Curtir · HTTP 429", self.link.diagnostic())
        self.f.session.generation += 1
        self.assertNotIn("429", self.link.diagnostic())

    async def test_real_uri_and_timeline_required(self):
        f = self.f
        device = candidate(f.listing, "PC")
        for field, value in [("id", "b"*22), ("uri", None), ("is_local", True),
                             ("duration_ms", 2000), ("type", "episode"), ("name", "lua")]:
            self.assertFalse(matches(dict(f.state, item=dict(f.item, **{field:value})), f.media, device))
        for field, value in [("progress_ms", 1), ("is_playing", False), ("currently_playing_type", "ad")]:
            self.assertFalse(matches(dict(f.state, **{field:value}), f.media, device))

    async def test_pending_generation_and_other_player(self):
        self.bind()
        self.assertFalse(self.link.target(replace(self.f.media.state, player="firefox")))
        self.assertEqual(self.link.target(self.f.media.state)[1], self.f.item["uri"])
        results = []
        self.link.verify(self.link(), Gio.Cancellable(), lambda *args: results.append(args))
        self.f.responses.pop()()
        self.f.media.target_generation += 1
        self.f.flush()
        self.assertFalse(results[0][0])
        self.assertFalse(self.link())

    async def test_connect_switch_invalidates_other_dispatches_without_gsmtc_event(self):
        self.bind()
        results = []

        def verify():
            self.link.verify(self.link(), Gio.Cancellable(), lambda *args: results.append(args))
            self.f.flush()

        verify()
        live = results[0][0]
        self.assertTrue(live())
        self.f.device["id"] = "another-computer"
        verify()
        self.assertEqual(results[-1], (None, None, "local"))
        self.assertFalse(live())
        self.assertIsNone(self.link())
        self.assertIsNone(self.link.target(self.f.media.state))
        self.refresh()
        self.assertIsNone(self.link())
        self.assertTrue(self.link.offer)

    async def test_playlist_recovers_from_read_error_on_shared_update(self):
        options = PlaylistOptions(uri="spotify:playlist:" + "p"*22)
        self.f.session.tokens.scopes = PLAY
        self.f.state["context"] = {"uri": options.uri}
        playlists = SpotifyPlaylists(self.f, self.f.session, None)
        playlists.identity = self.link
        playlists.state_error = "network"
        self.assertEqual(playlists.status("panel", options), "local")
        self.bind()
        self.assertEqual(playlists.status("panel", options), "active")
        self.f.state["context"] = None
        self.refresh()
        self.assertEqual(playlists.status("panel", options), "inactive")

    def offset_track(self, drift, *, playing):
        f = self.f
        f.item.update(duration_ms=199667 + drift, album={"name": "Exemplo"})
        f.media.state = replace(f.media.state, playback=Playback.PLAYING if playing else Playback.PAUSED,
                                track=replace(f.media.state.track, album="Exemplo", duration_us=199667000))
        f.state.update(is_playing=playing, progress_ms=5000)
        f.media.position_us = lambda: 5000000
        self.link.clock = lambda: 100
        self.refresh()

    def second_sample(self):
        self.link.clock = lambda: 101.25
        handle = self.link.followup
        self.assertIsNotNone(handle)
        handle._run()
        handle.cancel()
        self.f.flush()

    async def test_paused_desktop_rounding_and_write_guard(self):
        self.bind()
        self.offset_track(4999, playing=False)
        self.assertIsNone(self.link())
        self.second_sample()
        bound = self.link()
        self.assertIsNotNone(bound)
        results = []

        def verify():
            self.link.verify(bound, Gio.Cancellable(), lambda live, *_: results.append(bool(live and live())))
            self.f.flush()

        verify()
        self.f.state.update(progress_ms=6000)
        self.f.media.position_us = lambda: 6000000
        verify()
        self.assertEqual(results, [True, False])
        self.assertIsNone(self.link())

    async def test_offset_requires_same_item_duration_and_stationary_pause(self):
        f = self.f
        for drift in (4998, 5002, -4998, -5002):
            self.offset_track(drift, playing=False)
            self.assertIsNone(self.link.followup)
            self.assertIn("duração", self.link.error)
        for change in ("posição", "duração", "URI", "pausa"):
            with self.subTest(change=change):
                self.offset_track(4999, playing=False)
                if change == "posição":
                    f.state.update(progress_ms=5200)
                    f.media.position_us = lambda: 5200000
                elif change == "duração":
                    f.item["duration_ms"] += 1
                elif change == "URI":
                    f.item.update(id="b"*22, uri="spotify:track:" + "b"*22)
                else:
                    f.state.update(is_playing=True)
                self.second_sample()
                self.assertIsNone(self.link.offer)
                self.assertIsNone(self.link.alignment)

    async def test_rounded_offset_while_playing(self):
        for drift in (4999, 5001, -5000):
            self.offset_track(drift, playing=True)
            self.assertIsNone(self.link.offer)
            self.f.media.position_us = lambda: 6250000
            self.f.state.update(progress_ms=6250)
            self.second_sample()
            self.assertTrue(self.link.offer)

    async def test_duration_exception_needs_two_advancing_clocks(self):
        f = self.f
        f.item.update(duration_ms=95000, album={"name": "Exemplo"})
        f.media.state = replace(f.media.state, track=replace(f.media.state.track, album="Exemplo"))
        self.link.clock = lambda: 100
        self.refresh()
        self.assertFalse(self.link.offer)
        self.assertTrue(self.link.followup)
        def second():
            handle = self.link.followup
            handle._run()
            handle.cancel()
            f.flush()
        self.link.clock = lambda: 101.25
        second()
        self.assertFalse(self.link.offer)
        self.refresh()
        self.link.clock = lambda: 102.50
        f.media.position_us = lambda: 6250000
        f.state.update(progress_ms=6250)
        second()
        self.assertTrue(self.link.offer)
        self.assertIsNotNone(self.link.alignment)

    async def test_timeout_and_closed(self):
        self.bind()
        self.link.expires = 0
        self.assertFalse(self.link())
        self.f.media.available = False
        self.refresh_without_player()

    def refresh_without_player(self):
        self.link.sync(True)
        self.assertFalse(self.link.timer)
        self.assertFalse(self.link())
