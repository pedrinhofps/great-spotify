"""Biblioteca, sessão e quadros da 5B com transporte e relógio controlados."""

from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from urllib.parse import parse_qs, urlsplit

from great_spotify.appearance import Appearance
from great_spotify.artwork import ArtworkImage
from great_spotify.control_visual import ControlVisual, Feedback
from great_spotify.like_visual import example, snapshot
from great_spotify.mpris_state import MediaState, Playback, Track, SPOTIFY
from great_spotify.now_playing import sample_cover
from great_spotify.personalization import canonical_visual, compose_theme
from great_spotify.render import Surface, VisualEngine
from great_spotify.runtime import ControlEffect
from great_spotify.settings import ACTION_PREFIX, read_settings
from great_spotify.spotify_api import SpotifyApi
from great_spotify.spotify_http import HttpResult
from great_spotify.spotify_library import READ, TOGGLE, SpotifyLibrary, target_for, track_uri
from great_spotify.spotify_session import SpotifySession
from great_spotify.visual_assets import AssetStore
from great_spotify.wide import WideStyle, example as wide_example, project
from test_spotify_web import FakeAuthorization, FakeHttp, FakeVault, ImmediateConnectionFile, oauth_response
from test_visual import SPLIT, pixels

ID_A = "A" * 22
ID_B = "B" * 22
URI_A = "spotify:track:" + ID_A
URI_B = "spotify:track:" + ID_B
A = (":1.10", URI_A)
B = (":1.10", URI_B)


class LibraryTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.now, self.timers = 1000, {}
        self.http = FakeHttp()
        self.session = SpotifySession(self.http, ImmediateConnectionFile(Path(directory.name, "config")),
                                      FakeVault(False), FakeAuthorization, clock=lambda: self.now,
                                      monotonic=lambda: self.now)
        self.api = SpotifyApi(self.session, self.http, clock=lambda: self.now)
        self.library = SpotifyLibrary(self.api, self.session, self.schedule, clock=lambda: self.now)
        self.session.initialize()
        self.addCleanup(self.session.close)
        self.addCleanup(self.api.close)
        self.addCleanup(self.library.close)
        self.identifier = "1" * 32

    def schedule(self, delay, callback):
        token = object()
        self.timers[token] = self.now + delay, callback
        return lambda: self.timers.pop(token, None)

    def advance(self, seconds):
        self.now += seconds
        for token, (deadline, callback) in tuple(self.timers.items()):
            if deadline <= self.now and token in self.timers:
                del self.timers[token]
                callback()

    def authorize(self, scopes, granted=None):
        self.session.connect(self.identifier, scopes)
        self.session.pending.complete()
        self.respond(oauth_response(" ".join(scopes if granted is None else granted)))
        self.library.sync()

    def respond(self, data=None, *, error="", retry=None, status=200, index=-1, cache_seconds=None):
        self.http.respond(HttpResult(data, error, retry, cache_seconds, status), index)

    def assert_call(self, method, path, uri=None):
        actual, url, *_ = self.http.requests[-1]
        parts = urlsplit(url)
        self.assertEqual((actual, parts.path), (method, "/v1" + path))
        self.assertEqual(parse_qs(parts.query), {"uris": [uri]} if uri else {})

    def confirm(self, account="conta-teste"):
        self.library.request_account()
        self.assert_call("GET", "/me")
        self.respond({"account_id": account, "display_name": "Conta de teste", "type": "user"})
        self.library.confirm(account, self.session.generation)

    def test_uri_requires_spotify_owner_and_matching_evidence(self):
        base = MediaState(player=SPOTIFY, playback=Playback.PAUSED, track=Track(url=URI_A))
        self.assertEqual(track_uri(base), URI_A)
        self.assertEqual(track_uri(replace(base, track=Track(url=f"https://open.spotify.com/track/{ID_A}?si=ok"))), URI_A)
        self.assertEqual(track_uri(replace(base, track=Track(track_id=f"/com/spotify/track/{ID_A}"))), URI_A)
        samples = ["spotify:album:" + ID_A, "spotify:episode:" + ID_A, "spotify:playlist:" + ID_A,
                   "spotify:ad:" + ID_A, "spotify:local:artista:album:musica:100", "file:///faixa.mp3", ID_A,
                   f"https://open.spotify.com.evil.test/track/{ID_A}", f"https://open.spotify.com/track/{ID_A}/x"]
        for url in samples:
            with self.subTest(url=url):
                self.assertEqual(track_uri(replace(base, track=Track(url=url))), "")
        self.assertEqual(track_uri(replace(base, track=Track(url=URI_B, track_id=f"/com/spotify/track/{ID_A}"))), "")
        self.assertEqual(track_uri(replace(base, track=Track(title="A", track_id=f"/generic/{ID_A}"))), "")
        self.assertEqual(track_uri(replace(base, player="org.mpris.MediaPlayer2.firefox")), "")
        self.assertEqual(target_for(None, base), ("unavailable", None))

    def test_incremental_permissions_and_denial_preserve_read_session(self):
        self.authorize(frozenset())
        self.library.set_targets([A])
        self.assertEqual(self.library.state_for(A), "insufficient_scope")
        self.assertEqual(len(self.http.requests), 1)
        self.authorize(READ)
        self.assert_call("GET", "/me/library/contains", URI_A)
        self.respond([True])
        self.assertEqual(self.library.state_for(A), "on")
        previous = self.session.tokens
        generation = self.session.generation
        self.session.connect(self.identifier, TOGGLE)
        self.assertEqual(self.session.pending.scopes, TOGGLE)
        self.session.pending.done("denied", None, None, None)
        self.assertIs(self.session.tokens, previous)
        self.assertEqual(self.session.generation, generation)
        self.assertEqual(self.session.state, "denied")
        self.assertEqual(self.library.state_for(A), "on")
        results = []
        self.library.toggle(A, lambda: True, results.append)
        self.assertEqual(results, ["insufficient_scope"])
        self.session.connect(self.identifier, TOGGLE)
        self.session.pending.complete()
        self.respond(oauth_response("user-library-modify"))
        self.assertIs(self.session.tokens, previous)
        self.assertEqual(self.session.state, "insufficient_scope")

    def test_consent_survives_instances_only_for_matching_verified_account_and_scopes(self):
        self.authorize(TOGGLE)
        self.confirm("original")
        def reopen(identity):
            self.library.close()
            self.library = SpotifyLibrary(self.api, self.session, self.schedule)
            self.library.request_account()
            self.respond({"account_id": identity, "type": "user"})
            return self.library.confirmed
        self.assertFalse(reopen("outra"))
        self.assertTrue(reopen("original"))
        tokens = self.session.tokens
        self.session.tokens = replace(tokens, scopes=READ)
        self.assertFalse(reopen("original"))
        self.session.tokens = tokens
        self.assertTrue(reopen("original"))
        self.library.confirm("original", self.session.generation, False)
        self.assertFalse(reopen("original"))

    def test_revocation_before_dispatch_prevents_pending_write(self):
        self.authorize(TOGGLE)
        self.confirm()
        results = []
        self.library.toggle(A, lambda: True, results.append)
        self.library.confirm("conta-teste", self.session.generation, False)
        self.respond([False])
        self.assertEqual(results, ["cancelled"])
        self.assertFalse(any(method == "PUT" for method, *_ in self.http.requests))

    def test_account_confirmation_is_bound_to_generation(self):
        self.authorize(TOGGLE)
        self.library.set_targets([A])
        self.respond([False])
        results = []
        self.library.toggle(A, lambda: True, results.append)
        self.assertEqual(results, ["account"])
        self.respond({"account_id": "conta", "type": "user"})
        generation = self.session.generation
        self.library.confirm("diferente", generation)
        self.library.confirm("conta", generation - 1)
        self.assertFalse(self.library.confirmed)
        self.library.confirm("conta", generation)
        self.assertTrue(self.library.confirmed)
        self.session.set_client_id("2" * 32)
        self.assertIsNone(self.library.status()["account"])
        self.assertEqual(self.library.state_for(A), "unauthorized")

    def test_read_dedup_cache_revalidation_and_no_demand(self):
        self.authorize(READ)
        self.library.set_targets([A, A, (":1.20", URI_A)])
        self.assertEqual(len(self.http.requests), 2)
        self.respond([False], cache_seconds=0)
        self.assertEqual(self.library.state_for(A), "off")
        self.assertFalse(self.api.cache)
        self.advance(59)
        self.assertEqual(len(self.http.requests), 2)
        self.advance(1)
        self.respond([True])
        self.assertEqual(self.library.state_for(A), "on")
        self.library.set_targets([])
        self.advance(120)
        self.assertEqual(len(self.http.requests), 3)
        self.assertEqual(self.library.readings, {})
        self.library.set_targets([A])
        self.assertEqual(self.library.state_for(A), "loading")
        self.assertEqual(len(self.http.requests), 4)

    def test_new_demand_cannot_join_a_cancelled_read_of_same_uri(self):
        self.authorize(READ)
        self.library.set_targets([A])
        self.library.set_targets([])
        self.library.set_targets([A])
        self.assertEqual(len(self.http.requests), 3)
        self.respond([True], index=-2)
        self.assertEqual(self.library.state_for(A), "loading")
        self.respond([False])
        self.assertEqual(self.library.state_for(A), "off")

    def test_invalid_results_and_retry_after(self):
        self.authorize(READ)
        self.library.set_targets([A])
        for bad in ([], [1], [False, True], {"saved": False}, None):
            with self.subTest(bad=bad):
                self.respond(bad)
                self.assertEqual(self.library.state_for(A), "connection")
                self.advance(30)
        self.respond(error="rate_limited", retry=66)
        self.assertEqual(self.library.state_for(A), "rate_limited")
        self.advance(66)
        self.respond(error="quota_exceeded", retry=140)
        self.assertEqual(self.library.state_for(A), "quota_exceeded")
        n = len(self.http.requests)
        self.advance(139)
        self.assertEqual(len(self.http.requests), n)

    def test_toggle_deduplicates_press_and_updates_shared_projection(self):
        self.authorize(TOGGLE)
        self.confirm()
        peer = (":1.20", URI_A)
        self.library.set_targets([A, peer])
        results = []
        self.library.toggle(A, lambda: True, results.append)
        self.library.toggle(peer, lambda: True, results.append)
        self.assert_call("GET", "/me/library/contains", URI_A)
        self.assertEqual(len(self.http.requests), 3)
        self.respond([False])
        self.assert_call("PUT", "/me/library", URI_A)
        self.assertEqual(self.library.state_for(peer), "working")
        self.respond()
        self.assert_call("GET", "/me/library/contains", URI_A)
        self.respond([True])
        self.assertEqual(results, ["on"])
        self.assertEqual(self.library.state_for(peer), "on")
        self.library.toggle(peer, lambda: True, results.append)
        self.respond([True])
        self.assert_call("DELETE", "/me/library", URI_A)
        self.respond()
        self.respond([False])
        self.assertEqual(results, ["on", "off"])
        self.assertEqual(self.library.state_for(A), "off")
        self.assertEqual([method for method, *_ in self.http.requests if method != "GET"], ["POST", "PUT", "DELETE"])

    def test_ambiguous_write_reconciles_without_repeat_or_celebration(self):
        self.authorize(TOGGLE)
        self.confirm()
        self.library.set_targets([A])
        self.respond([False])
        results = []
        self.library.toggle(A, lambda: True, results.append)
        self.respond([False])
        self.respond(error="unavailable")
        self.assert_call("GET", "/me/library/contains", URI_A)
        self.respond([True])
        self.assertEqual(results, ["unconfirmed"])
        self.assertEqual(self.library.state_for(A), "on")
        self.assertEqual(sum(method == "PUT" for method, *_ in self.http.requests), 1)

    def test_preflight_cancels_before_dispatch_when_origin_is_gone(self):
        self.authorize(TOGGLE)
        self.confirm()
        self.library.set_targets([A])
        results = []
        self.library.toggle(A, lambda: False, results.append)
        self.library.set_targets([B])
        self.respond([True], index=-2)
        self.assertEqual(results, ["cancelled"])
        self.assertFalse(any(method == "DELETE" for method, *_ in self.http.requests))
        self.respond([False])
        self.assertEqual(self.library.state_for(B), "off")

    def test_dispatched_write_stays_on_original_track_then_disconnection_discards_data(self):
        self.authorize(TOGGLE)
        self.confirm()
        self.library.set_targets([A])
        results = []
        self.library.toggle(A, lambda: True, results.append)
        self.respond([False])
        self.library.set_targets([B])
        self.respond([False])
        self.respond(index=-2)
        self.assert_call("GET", "/me/library/contains", URI_A)
        self.session.disconnect()
        self.respond([True])
        self.assertEqual(results, ["cancelled"])
        self.assertEqual(self.library.state_for(B), "unauthorized")
        self.assertIsNone(self.library.account)

    def test_owner_change_and_revocation_drop_snapshot(self):
        self.authorize(READ)
        self.library.set_targets([A])
        self.respond([True])
        peer = (":1.11", URI_A)
        self.library.set_targets([peer])
        self.assertEqual(self.library.state_for(peer), "loading")
        self.respond(error="unauthorized")
        self.respond(error="invalid_grant")
        self.assertEqual(self.library.state_for(peer), "revoked")

    def test_expired_refresh_is_distinct_from_early_revocation(self):
        self.authorize(READ)
        self.library.set_targets([A])
        self.respond([True])
        self.advance(181 * 86400)
        self.assertEqual(self.http.requests[-1][0], "POST")
        self.respond(error="invalid_grant")
        self.assertEqual(self.library.state_for(A), "expired")
        self.assertIsNone(self.session.tokens)



class LikePixels(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.engine = VisualEngine(AssetStore(Path(directory.name)))
        self.asset = self.engine.import_image(SPLIT)

    def frame(self, mode="solid", sample="on", **settings):
        raw = {"schemaVersion": 1, "backgroundMode": mode, "background": {"asset": self.asset}, **settings}
        style = Appearance.read(raw, like=True)
        state, music, control, _ = example(style, ControlVisual.read(raw, "like"), sample)
        return self.engine.frame(Surface.LCD, "like", style, state, music, control)

    def test_five_backgrounds_and_special_feedback(self):
        frames = {self.frame(mode) for mode in ("solid", "gradient", "transparent", "image", "cover")}
        self.assertEqual(len(frames), 5)
        for sample in ("off", "no_music", "unauthorized", "unsupported", "connection", "working", "removed"):
            self.assertNotEqual(self.frame(sample=sample), self.frame())
        self.assertNotEqual(self.frame(sample="added"), self.frame())
        no_animation = {"animate": False, "likeAnimation": False, "feedbackMs": 0}
        self.assertEqual(self.frame(sample="added", controls=no_animation), self.frame(controls=no_animation))
        effect = ControlEffect(0, 0, burst_end=1.5)
        style = ControlVisual.read(None, "like")
        self.assertGreater(effect.frame(1.0, style).burst, effect.frame(1.3, style).burst)
        self.assertEqual(effect.frame(1.5, style), Feedback())

    def test_state_images_styles_intact_cover_and_connection_symbol(self):
        raw = {"schemaVersion": 1, "backgroundMode": "cover", "stateOn": {"asset": self.asset},
               "controls": {"glow": True, "showStateText": True, "likeSymbol": "heart",
                            "on": {"text": "Salva", "color": "#ffaacc", "opacity": 49,
                                   "textColor": "#ffeedd", "textSize": 20}}}
        style, options = Appearance.read(raw, like=True), ControlVisual.read(raw, "like")
        self.assertNotEqual(self.frame(**raw), self.frame(**{**raw, "stateOn": {}}))
        self.assertNotEqual(self.frame(sample="unauthorized"), self.frame(sample="unauthorized", controls={"likeError": False}))
        state = replace(wide_example("paused"), player=SPOTIFY)
        intact = ArtworkImage(sample_cover().surface, intact=True)
        status, music, control, _ = snapshot(state, style, options, "on", intact)
        self.assertEqual(control.official_mark, "like-saved")
        a = self.engine.frame(Surface.LCD, "like", style, status, music, control)
        b = self.engine.frame(Surface.LCD, "like", style, status, music,
                              replace(control, cover_crop=False, cover_darken=100))
        self.assertEqual(a, b)

    def test_themed_like_serialization_and_optional_wide_layout(self):
        raw = {"schemaVersion": 1, "backgroundMode": "cover", "controls": {"likeArtist": True}}
        effective = compose_theme("like", raw, {"backgroundMode": "gradient", "textColor": "#fedcab"}, False)
        self.assertEqual(effective["backgroundMode"], "cover")
        self.assertEqual(effective["textColor"], "#fedcab")
        self.assertEqual(read_settings({"visual": effective}, ACTION_PREFIX + "like").to_host()["visual"]["controls"],
                         canonical_visual("like", effective)["controls"])
        state = wide_example("paused")
        style = WideStyle.read({"schemaVersion": 1, "showLike": True})
        visible = project(state, style, 0, liked="on")
        hidden = project(state, style, 0)
        self.assertIn(("Like", "Curtida"), visible.indicators)
        self.assertEqual(hidden.indicators, ())
        self.assertNotEqual(self.engine.wide_frame(style, visible), self.engine.wide_frame(style, hidden))
