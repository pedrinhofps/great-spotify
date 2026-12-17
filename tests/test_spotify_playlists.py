"""Catálogo, segurança do destino e reconciliação com API simulada."""

from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from types import SimpleNamespace
import unittest

from great_spotify.playlist_memory import PlaylistMemory
from great_spotify.playlist_options import PlaylistOptions
from great_spotify.spotify_catalog import PRIVATE, SAVED, content_uri, parse_content
from great_spotify.spotify_http import HttpResult
from great_spotify.spotify_playlists import PLAY, SpotifyPlaylists, parse_state

PLAYLIST = "spotify:playlist:" + "P" * 22
ALBUM = "spotify:album:" + "Q" * 22
FIRST = "spotify:track:" + "A" * 22
SECOND = "spotify:track:" + "B" * 22
DEVICE = {"id": "desktop-id", "name": "Desktop de ensaio", "type": "Computer",
          "is_active": True, "is_restricted": False, "is_private_session": False,
          "supports_volume": True, "volume_percent": 31}
PHONE = {**DEVICE, "id": "phone-id", "type": "Smartphone", "name": "Telefone", "is_active": False}


def result(data=None, status=200):
    return HttpResult(data, status=status)


def item(uri=FIRST, **fields):
    _, kind, identity = uri.split(":")
    return {"type": kind, "id": identity, "uri": uri, "name": "Dados fictícios",
            "duration_ms": 180000, "is_playable": True, **fields}


class API:
    def __init__(self):
        self.calls = []
        self.calls_pending = []
        self.waiting = False
        self.context = ALBUM
        self.track = FIRST
        self.playing = True
        self.position = 45000
        self.timestamp = 1
        self.device = DEVICE.copy()
        self.listed = [self.device, PHONE]
        self.shuffle = False
        self.repeat = "off"
        self.contents = [item(), item(SECOND)]
        self.snapshot = "rev-1"
        self.fail_items = ""
        self.fail_write = {}
        self.ignore_write = set()

    def request(self, method, path, callback, **options):
        self.calls.append((method, path, options))
        if self.waiting:
            self.calls_pending.append((method, path, callback, options))
        else:
            callback(self.reply(method, path, options))
        return lambda: None

    def reply(self, method, path, options):
        if method == "PUT":
            self.assert_device(options)
            name = path.rsplit("/", 1)[1]
            if name in self.fail_write:
                return HttpResult(error=self.fail_write[name])
            if name not in self.ignore_write:
                body, query = options.get("body"), options["query"]
                if name in ("play", "pause"):
                    self.playing = name == "play"
                    self.timestamp += 1
                if body:
                    self.context = body.get("context_uri", "")
                    offset = body.get("offset", {})
                    self.track = body["uris"][0] if "uris" in body else (
                        offset.get("uri") or self.contents[offset.get("position", 1 if self.shuffle else 0)]["uri"])
                    self.position = body.get("position_ms", 0)
                if name == "shuffle":
                    self.shuffle = query["state"] == "true"
                if name == "repeat":
                    self.repeat = query["state"]
                if name == "volume":
                    self.device["volume_percent"] = query["volume_percent"]
            return result(status=204)
        if path.endswith(("/items", "/tracks")) and path.startswith(("/playlists/", "/albums/")):
            if self.fail_items:
                return HttpResult(error=self.fail_items)
            return result({"offset": 0, "items": [{"item": track} for track in self.contents]
                           if path.endswith("/items") else self.contents, "total": len(self.contents), "next": None})
        if path.startswith("/playlists/"):
            return result(item(PLAYLIST, snapshot_id=self.snapshot, items={"total": len(self.contents)}))
        if path.startswith("/albums/"):
            return result(item(ALBUM, total_tracks=len(self.contents)))
        if path.startswith("/tracks/"):
            return result(item(SECOND))
        if path == "/me":
            return result({"account_id": "laboratorio", "type": "user", "display_name": "Conta fictícia"})
        if path == "/me/player/devices":
            return result({"devices": self.listed})
        if path == "/me/player":
            return result({"context": {"uri": self.context} if self.context else None, "item": item(self.track),
                           "is_playing": self.playing, "progress_ms": self.position, "timestamp": self.timestamp,
                           "device": dict(self.device), "shuffle_state": self.shuffle, "repeat_state": self.repeat})
        if path == "/me/playlists":
            values = {"items": [item(PLAYLIST)], "next": "https://api.spotify.com/v1/me/playlists?offset=10&limit=10"}
            return result(values)
        if path == "/me/tracks":
            return result({"items": [{"track": item(SECOND)}], "next": None})
        if path == "/search":
            return result({"albums": {"items": [item(ALBUM)], "next": None}})
        raise AssertionError((method, path))

    @staticmethod
    def assert_device(options):
        if options["query"].get("device_id") != DEVICE["id"] or options["scopes"] != PLAY:
            raise AssertionError("Escrita sem o destino explícito autorizado.")

    def writes(self):
        return [(path, values.get("body"), values["query"]) for method, path, values in self.calls if method == "PUT"]


class PlaylistsTests(unittest.TestCase):
    def setUp(self):
        scratch = TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.path = Path(scratch.name) / "positions.json"
        self.clock = 10000
        self.memory = PlaylistMemory(self.path, lambda: self.clock)
        self.api = API()
        self.session = SimpleNamespace(generation=1, state="connected", initialize=lambda: None,
                                       tokens=SimpleNamespace(scopes=PLAY | PRIVATE | SAVED))
        self.timers = []
        self.service = SpotifyPlaylists(self.api, self.session, self.memory, clock=lambda: self.clock,
                                        later=self.schedule)
        self.options = PlaylistOptions(device_mode="manual", uri=PLAYLIST)
        self.out = []

    def schedule(self, delay, callback):
        entry = (delay, callback)
        self.timers.append(entry)
        return lambda: self.timers.remove(entry) if entry in self.timers else None

    def allow(self, context="one"):
        options = []
        self.service.offer(context, options.append, None)
        offer = options[-1].data
        self.assertTrue(self.service.confirm(context, offer["ticket"], 0))

    def start(self, options=None, current=lambda: True):
        self.service.start("one", options or self.options, current, lambda *args: self.out.append(args))

    def expect(self, label):
        self.assertEqual(self.out[-1][0], label)

    def test_identifiers_and_response_metadata(self):
        identifier = PLAYLIST.split(":")[-1]
        for accepted in (PLAYLIST, f"https://open.spotify.com/intl-pt/playlist/{identifier}?si=abc",
                         f"https://open.spotify.com/playlist/{identifier}/"):
            self.assertEqual(content_uri(accepted), PLAYLIST)
        for bad in (f"https://open.spotify.com@other.invalid/playlist/{identifier}", "spotify:collection:tracks",
                    f"https://open.spotify.com:443/playlist/{identifier}", f"https://open.spotify.com/playlist/{identifier}#x",
                    "spotify:track:xyz", "https://spotify.link/xx", f"https://other.invalid/playlist/{identifier}"):
            self.assertEqual(content_uri(bad), "", bad)
        self.assertIsNone(parse_content(item(PLAYLIST, type="track")))
        content = parse_content(item(PLAYLIST, items={"total": 3}, images=[{"url": "file:///tmp/test.png"}]), with_cover=True)
        self.assertEqual((content.total, content.track_total, content.cover), (3, None, ""))

    def test_browse_sources_and_page(self):
        found = []
        self.service.catalog.browse("mine", "", 0, found.append, None)
        self.assertEqual(found[-1].data["next"], 10)
        self.assertEqual(found[-1].data["results"][0]["uri"], PLAYLIST)
        self.service.catalog.browse("mine", "inexistente", 10, found.append, None, fresh=True)
        self.assertFalse(found[-1].data["results"])
        self.assertEqual(self.api.calls[-1][2]["cache_seconds"], 0)
        self.service.catalog.browse("album", "dados", 0, found.append, None)
        self.assertEqual(found[-1].data["results"][0]["uri"], ALBUM)
        self.service.catalog.browse("saved", "", 0, found.append, None)
        self.assertEqual(found[-1].data["results"][0]["uri"], SECOND)
        self.assertEqual(self.api.calls[-1][2]["scopes"], SAVED)

    def test_playlist_mosaic_is_eligible_for_the_shared_artwork_loader(self):
        from great_spotify.artwork import cover_source

        mosaic = "https://mosaic.scdn.co/640/" + "a" * 160
        for url in (mosaic, mosaic.replace("mosaic.scdn.co", "mosaic.scdn.co.example"),
                    mosaic.replace("/640/", "/image/"), mosaic + "?target=elsewhere"):
            with self.subTest(url=url):
                content = parse_content(item(PLAYLIST, images=[{"url": url}]), with_cover=True)
                source = cover_source(url, self.path.parent)
                if url == mosaic:
                    self.assertEqual(content.cover, mosaic)
                    self.assertTrue(source.intact)
                else:
                    self.assertEqual(content.cover, "")
                    self.assertIsNone(source)

    def test_account_list_follows_validated_pages_and_reports_errors_separately(self):
        from gi.repository import Gio

        self.api.waiting = True
        results = []
        self.service.catalog.my_playlists(results.append, Gio.Cancellable())
        _, path, reply, opts = self.api.calls_pending.pop(0)
        self.assertEqual((path, opts["query"]), ("/me/playlists", {"limit": 50, "offset": 0}))
        self.assertEqual(opts["scopes"], PRIVATE)
        next_url = "https://api.spotify.com/v1/me/playlists?offset=1&limit=50"
        reply(result({"offset": 0, "items": [item(PLAYLIST)], "next": next_url}))
        self.assertEqual(results[-1].data["results"][0]["uri"], PLAYLIST)
        self.assertTrue(results[-1].data["more"])
        _, _, reply, opts = self.api.calls_pending.pop(0)
        self.assertEqual(opts["query"]["offset"], "1")
        reply(HttpResult(error="forbidden"))
        self.assertEqual(results[-1].error, "forbidden")
        self.service.catalog.my_playlists(results.append, Gio.Cancellable())
        _, _, reply, _ = self.api.calls_pending.pop(0)
        reply(result({"offset": 0, "items": [], "next": None}))
        self.assertEqual(results[-1].data, {"results": [], "more": False})
        self.service.catalog.my_playlists(results.append, Gio.Cancellable())
        _, _, reply, _ = self.api.calls_pending.pop(0)
        reply(result({"offset": 0, "items": [item(PLAYLIST)], "next": next_url.replace("offset=1", "offset=0")}))
        self.assertEqual(results[-1].error, "invalid_response")
        self.assertEqual(self.api.calls_pending, [])

    def test_active_phone_and_tv_cannot_be_confirmed(self):
        self.api.listed = [{**PHONE, "is_active": True}, {**DEVICE, "type": "TV"}]
        responses = []
        self.service.offer("one", responses.append, None)
        offer = responses[-1].data
        for index, entry in enumerate(offer["devices"]):
            self.assertFalse(entry["eligible"])
            self.assertFalse(self.service.confirm("one", offer["ticket"], index))
        self.assertEqual(self.service.destination("one"), {"state": "destination"})

    @patch("great_spotify.spotify_playlists.socket.gethostname", return_value="Desktop de ensaio")
    def test_local_default_rechecks_playback_and_current_id(self, _hostname):
        self.service.local = lambda: ("owner", self.api.track, self.api.playing, self.api.position)
        options = PlaylistOptions(uri=PLAYLIST)
        self.start(options)
        self.expect("started")
        self.assertEqual(self.service.confirmed, {})
        self.api.device["id"] = "novo-id"
        with patch.object(self.api, "assert_device") as validate:
            self.start(options)
            self.expect("started")
            self.assertEqual(validate.call_args.args[0]["query"]["device_id"], "novo-id")

    @patch("great_spotify.spotify_playlists.socket.gethostname", return_value="Desktop de ensaio")
    def test_auto_refuses_remote_ambiguous_and_different_track(self, _hostname):
        self.service.local = lambda: ("owner", SECOND, True, self.api.position)
        options = PlaylistOptions(uri=PLAYLIST)
        for listed in ([DEVICE], [DEVICE, {**DEVICE, "id": "outro", "is_active": False}],
                       [{**DEVICE, "type": "TV"}], [{**DEVICE, "type": "Smartphone"}], []):
            self.api.listed = listed
            self.start(options)
            self.expect("local")
            self.assertFalse(self.api.writes())

    def test_never_defaults_to_connect_and_scope_is_checked(self):
        self.start()
        self.expect("destination")
        self.assertEqual(self.api.calls, [])
        self.session.tokens.scopes = PRIVATE
        self.start()
        self.expect("insufficient_scope")
        self.assertFalse(self.api.writes())

    def test_target_names_do_not_prove_identity_and_restricted_device(self):
        self.allow()
        self.api.device = {**DEVICE, "id": PHONE["id"]}
        self.start()
        self.expect("unavailable")
        self.assertFalse(self.api.writes())
        self.api.device = DEVICE.copy()
        self.api.listed[0] = self.api.device
        self.allow()
        self.api.listed[0]["is_restricted"] = True
        self.start()
        self.expect("restricted")
        self.assertNotIn("one", self.service.confirmed)

    def test_stale_or_inactive_device_requires_reconfirmation(self):
        self.allow()
        self.api.listed[0]["is_active"] = False
        self.start()
        self.expect("unavailable")
        self.start()
        self.expect("destination")
        self.assertFalse(self.api.writes())

    def test_first_and_preferences_each_confirmed(self):
        self.allow()
        self.start(replace(self.options, shuffle="on", repeat="context", volume_mode="set", volume=22))
        self.expect("started")
        self.assertEqual(self.api.context, PLAYLIST)
        self.assertEqual(self.api.track, FIRST)
        self.assertTrue(self.api.shuffle)
        self.assertEqual(self.api.repeat, "context")
        self.assertEqual(self.api.device["volume_percent"], 22)
        self.assertEqual([p for p, _, _ in self.api.writes()],
                         ["/me/player/play", "/me/player/shuffle", "/me/player/repeat", "/me/player/volume"])

    @patch("great_spotify.spotify_playlists.socket.gethostname", return_value="Desktop de ensaio")
    def test_legacy_start_modes_and_shuffle_use_only_context_play(self, _hostname):
        self.service.local = lambda: ("owner", self.api.track, self.api.playing, self.api.position)
        self.api.fail_items = "forbidden"
        for mode in ("first", "random", "specific", "resume"):
            for shuffle in (False, True, None):
                with self.subTest(mode=mode, shuffle=shuffle):
                    self.api.context, self.api.shuffle = ALBUM, shuffle
                    self.api.calls.clear()
                    options = PlaylistOptions.read({**self.options.to_host(), "playlistStart": mode,
                                                    "playlistTrack": SECOND, "playlistFallback": "stop",
                                                    "playlistDeviceMode": "manual", "playlistAgain": "toggle",
                                                    "playlistMemory": "on", "playlistShuffle": "on",
                                                    "playlistRepeat": "track", "playlistVolumeMode": "set"})
                    self.start(options)
                    self.expect("started")
                    body = {"context_uri": PLAYLIST}
                    if shuffle is not False:
                        body["offset"] = {"position": 0}
                    self.assertEqual(self.api.writes(), [("/me/player/play", body, {"device_id": DEVICE["id"]})])
                    self.assertEqual(self.api.track, FIRST)
                    self.assertIs(self.api.shuffle, shuffle)
                    self.assertFalse(any(path.endswith("/items") for _, path, _ in self.api.calls))

    def test_empty(self):
        self.allow()
        self.api.contents.clear()
        self.service.set_targets({"one": (self.options, False)})
        self.start()
        self.expect("empty")

    def test_unbounded_retry_after_keeps_timer_representable(self):
        self.allow()
        self.api.waiting = True
        self.service.set_targets({"one": (self.options, False)})
        pending, self.api.calls_pending = self.api.calls_pending, []
        self.assertEqual(len(pending), 2)
        for _, _, callback, _ in pending:
            callback(HttpResult(error="quota_exceeded", retry_after=float("inf")))
        self.assertEqual(self.timers[0][0], 86_400_000)
        self.assertFalse(self.api.writes())

    def test_active_playlist_starts_over_whether_playing_or_paused(self):
        self.allow()
        self.api.context = PLAYLIST
        for playing in (True, False):
            self.api.playing, self.api.track, self.api.position = playing, SECOND, 28000
            self.start()
            self.expect("started")
            self.assertEqual((self.api.playing, self.api.track, self.api.position), (True, FIRST, 0))
            self.assertEqual(self.api.writes()[-1][1], {"context_uri": PLAYLIST, "offset": {"position": 0}})

    def test_individual_not_confused_with_same_song_in_album(self):
        self.allow()
        self.api.track = SECOND
        self.start(PlaylistOptions(device_mode="manual", uri=SECOND))
        self.expect("started")
        self.assertEqual(self.api.writes()[0][1], {"uris": [SECOND]})
        self.assertIsNone(parse_state({"item": item(SECOND)}).matches(SECOND))

    def test_revoked_session_removes_persisted_playback_positions(self):
        self.allow()
        self.api.context = PLAYLIST
        self.service.set_targets({"one": (replace(self.options, memory="on"), False)})
        self.assertTrue(self.path.is_file())
        self.session.tokens = None
        self.session.generation += 1
        self.service.sync_session()
        self.assertFalse(self.path.exists())
        self.assertFalse(self.service.confirmed)

    def test_memory_context_account_and_removed_track(self):
        self.allow()
        self.api.context, self.api.position = PLAYLIST, 21000
        resume = replace(self.options, memory="on")
        self.service.set_targets({"one": (resume, False)})
        self.assertEqual(self.memory.get(PLAYLIST)[:2], (FIRST, 21000))
        next_boot = PlaylistMemory(self.path, lambda: self.clock)
        next_boot.bind("laboratorio")
        self.assertEqual(next_boot.get(PLAYLIST)[:2], (FIRST, 21000))
        self.assertIsNone(next_boot.get(ALBUM))
        self.api.context = ALBUM
        self.start(resume)
        self.expect("started")
        self.assertEqual(self.api.position, 0)
        next_boot.bind("segunda-conta")
        self.assertIsNone(next_boot.get(PLAYLIST))

    def test_partial_and_ambiguous_write(self):
        self.allow()
        self.api.fail_write["shuffle"] = "timeout"
        self.start(replace(self.options, shuffle="on", repeat="track"))
        self.expect("partial")
        self.assertEqual(self.out[-1][1], ("Aleatório", "Repetição"))
        self.assertEqual(len(self.api.writes()), 2)
        self.api.context = ALBUM
        self.api.fail_write["play"] = "timeout"
        self.start()
        self.expect("timeout")
        self.assertEqual(len(self.api.writes()), 3)

    def test_204_with_no_effect_and_generation_change(self):
        self.allow()
        self.api.ignore_write.add("play")
        self.start()
        while self.timers and not self.out:
            _, callback = self.timers.pop(0)
            callback()
        self.expect("unconfirmed")
        self.assertEqual(len(self.api.writes()), 1)
        self.session.generation += 1
        self.start()
        self.expect("destination")

    def test_refusal_is_reported_without_a_fallback_write(self):
        self.allow()
        self.api.fail_write["play"] = "forbidden"
        self.start(replace(self.options, shuffle="on"))
        self.expect("forbidden")
        self.assertEqual(len(self.api.writes()), 1)

    def test_volume_unsupported_stays_partial_and_rate_limit_blocks_write(self):
        self.allow()
        self.api.device["supports_volume"] = False
        self.start(replace(self.options, volume_mode="set"))
        self.expect("partial")
        self.assertEqual(self.out[-1][1], ("Volume",))
        self.assertEqual(len(self.api.writes()), 1)
        self.api.context = ALBUM
        for err in ("rate_limited", "quota_exceeded"):
            self.api.fail_write["play"] = err
            self.start()
            self.expect(err)
            self.assertEqual(self.api.writes()[-1][0], "/me/player/play")

    def test_visual_count_is_independent_of_play(self):
        self.allow()
        episode = {"type": "episode", "uri": "spotify:episode:" + "E" * 22}
        self.api.contents = [item(), episode]
        targets = {"one": (self.options, False)}
        self.service.set_targets(targets, {PLAYLIST})
        self.assertEqual(self.service.content(PLAYLIST).track_total, 1)
        self.assertEqual(self.service.content(PLAYLIST).total, 2)
        self.assertFalse(self.api.writes())
        self.api.calls.clear()
        self.start()
        self.expect("started")
        self.assertFalse(any(path.endswith("/items") for _, path, _ in self.api.calls))

    def test_duplicate_tracks_start_by_position_under_shuffle(self):
        self.allow()
        self.api.shuffle = True
        self.api.contents = [item(), item()]
        self.start()
        self.expect("started")
        self.assertEqual(self.api.writes()[0][1], {"context_uri": PLAYLIST, "offset": {"position": 0}})

    def test_external_context_changes_without_track_change(self):
        self.allow()
        self.service.set_targets({"one": (self.options, False)})
        self.assertEqual(self.service.status("one", self.options), "inactive")
        self.api.context = PLAYLIST
        self.api.playing = False
        self.clock += 15
        self.service.sync()
        self.assertEqual(self.service.status("one", self.options), "paused")
        self.api.context = ALBUM
        self.clock += 15
        self.service.sync()
        self.assertEqual(self.service.status("one", self.options), "inactive")

    def test_cancel_before_write_and_poll_shared(self):
        self.allow()
        self.allow("two")
        self.service.set_targets({"one": (self.options, False), "two": (self.options, False)})
        counts = list((method, path) for method, path, _ in self.api.calls)
        self.assertEqual(counts.count(("GET", "/me/player")), 1)
        self.assertEqual(counts.count(("GET", "/playlists/" + PLAYLIST.split(":")[-1])), 1)
        self.start(current=lambda: False)
        self.assertEqual(self.api.writes(), [])
        self.service.set_targets({})
        self.assertFalse(self.service.metadata)
        self.assertFalse(self.timers)


if __name__ == "__main__":
    unittest.main()
