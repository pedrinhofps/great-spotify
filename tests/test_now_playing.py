"""Composição, cache de capas e eventos do Play/Pause sem Spotify ou hardware."""

import json
import os
from dataclasses import replace
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch

import cairo
from gi.repository import Gio

from great_spotify.appearance import Appearance, ImageLayer
from great_spotify.artwork import Artwork, ArtworkImage, COVER_EDGE, _public_addresses, cover_source, load_artwork
from great_spotify.mpris_state import MediaState, Playback, Track
from great_spotify.now_playing import PLAY_DEFAULT, music_state, play_frame, sample_cover
from great_spotify.render import MusicState, PROGRESS_STEPS, Surface, VisualEngine
from great_spotify.runtime import HostSession, PLAYPAUSE, PROGRESS_MS, load_manifest
from great_spotify.settings import read_settings
from great_spotify.visual_assets import AssetStore, decode_image, png_bytes

from test_visual import SPLIT, pixels

TRACK = Track(title="Canção 🪐 — 冬", artist="Luz do Norte", art_url="file:///fixture/capa.png",
              track_id="/faixa/primeira", duration_us=200_000_000)
PLAYING = MediaState(track=TRACK, playback=Playback.PLAYING, position_base_us=20_000_000,
                     position_anchor=10, rate=1.0)


class NowPlayingPixels(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.engine = VisualEngine(AssetStore(Path(temp.name)))
        self.split = ArtworkImage(decode_image(SPLIT))

    def frame(self, music, style=PLAY_DEFAULT, state=MusicState.PLAYING, cover=None, position=None):
        current = play_frame(music, state, style, position, cover)
        return self.engine.frame(Surface.LCD, "play", style, music=current)

    def test_five_backgrounds_show_pause_or_play_independently(self):
        own = self.engine.import_image(SPLIT)
        common = replace(PLAY_DEFAULT, radius=0, background_color="#402010", gradient_color="#0000ff",
                         gradient_angle=0, play=replace(PLAY_DEFAULT.play, show_title=False, separate_background=True))
        expected = {
            "cover": (255, 0, 0, 255), "solid": (64, 32, 16, 255), "transparent": (0, 0, 0, 0),
            "image": (255, 0, 0, 255),
        }
        for mode in (*expected, "gradient"):
            with self.subTest(mode=mode):
                style = replace(common, background_mode=mode, background=ImageLayer(own, crop=True))
                size, playing = pixels(self.frame(PLAYING, style, cover=self.split))
                _, paused = pixels(self.frame(PLAYING, style, MusicState.PAUSED, self.split))
                self.assertEqual(size, (196, 196))
                if mode == "gradient":
                    self.assertGreater(playing(183, 18)[2], 225)
                else:
                    self.assertEqual(playing(18, 18), expected[mode])
                if mode != "cover":
                    self.assertEqual(playing(18, 18), paused(18, 18))
                self.assertNotEqual(playing(98, 98), (240, 242, 245, 255))
                self.assertEqual(paused(98, 98), (240, 242, 245, 255))
                style = replace(style, play=replace(style.play, show_title=True, show_artist=True, show_progress=True))
                for state in (MusicState.PLAYING, MusicState.PAUSED):
                    _, details = pixels(self.frame(PLAYING, style, state, self.split, 60_000_000))
                    self.assertEqual(details(35, 188), (240, 242, 245, 255))
                    self.assertNotEqual(details(145, 188), details(35, 188))
                    self.assertTrue(any(details(x, y)[:3] == (240, 242, 245)
                                        for x in range(40, 155) for y in range(125, 174)))

    def test_central_crop_and_dim_are_limited_to_artwork(self):
        style = replace(PLAY_DEFAULT, radius=0, background_color="#234567",
                        play=replace(PLAY_DEFAULT.play, show_title=False, pause_darken=50))
        _, crop = pixels(self.frame(PLAYING, style, cover=self.split))
        _, pause = pixels(self.frame(PLAYING, style, MusicState.PAUSED, self.split))
        self.assertEqual(crop(0, 0), (255, 0, 0, 255))
        self.assertEqual(crop(195, 195), (0, 0, 255, 255))
        self.assertEqual(crop(21, 21), (255, 0, 0, 255))
        self.assertEqual(crop(180, 21), (0, 0, 255, 255))
        self.assertAlmostEqual(pause(21, 21)[0], 127, delta=1)
        style = replace(style, play=replace(style.play, cover_crop=False))
        _, contain = pixels(self.frame(PLAYING, style, MusicState.PAUSED, self.split))
        self.assertEqual(contain(21, 21), (35, 69, 103, 255))
        self.assertAlmostEqual(contain(21, 66)[0], 127, delta=1)

    def test_spotify_cover_uses_same_composition_and_adjustments_as_sample(self):
        cover = replace(self.split, intact=True)
        style = replace(PLAY_DEFAULT, play=replace(PLAY_DEFAULT.play, show_artist=True, pause_darken=50))
        for frame_style in (style, replace(style, symbol_x=12, symbol_y=-10, symbol_size=65,
                                           symbol_color="#008800", symbol_opacity=60, text_y=-4)):
            for state in (MusicState.PLAYING, MusicState.PAUSED):
                self.assertEqual(self.frame(PLAYING, frame_style, state, cover),
                                 self.frame(PLAYING, frame_style, state, self.split))
        size, paused = pixels(self.frame(PLAYING, style, MusicState.PAUSED, cover))
        self.assertEqual(size, (196, 196))
        self.assertEqual(paused(0, 0), (127, 0, 0, 255))
        self.assertEqual(paused(195, 0), (0, 0, 127, 255))
        self.assertEqual(paused(98, 98), (240, 242, 245, 255))

    def test_play_symbol_color_and_text_family_affect_distinct_pixels(self):
        style = replace(PLAY_DEFAULT, symbol_color="#27de81", font="DejaVu Sans")
        cover = replace(self.split, intact=True)
        for state in (MusicState.PLAYING, MusicState.PAUSED):
            _, sans = pixels(self.frame(PLAYING, style, state, cover))
            _, serif = pixels(self.frame(PLAYING, replace(style, font="DejaVu Serif"), state, cover))
            self.assertTrue(any(sans(x, 98) == (39, 222, 129, 255) for x in range(60, 136)))
            self.assertTrue(all(sans(x, 98) == serif(x, 98) for x in range(196)))
            self.assertTrue(any(sans(x, y) != serif(x, y) for y in range(160, 191) for x in range(196)))

    def test_playlist_cover_fills_tile_before_confirmation_and_preserves_custom_symbol(self):
        from great_spotify.control_visual import ControlVisual
        from great_spotify.playlist_visual import PLAYLIST_DEFAULT, snapshot
        from great_spotify.spotify_catalog import Content

        surface = cairo.ImageSurface(cairo.FORMAT_RGB24, 32, 32)
        cr = cairo.Context(surface)
        cr.set_source_rgb(1, 0, 0)
        cr.paint()
        cover = ArtworkImage(surface, intact=True)
        content = Content("spotify:playlist:" + "P" * 22, "Conteúdo selecionado")
        options = ControlVisual.read(None, "playlist")

        def frame(style):
            state, music, control, _ = snapshot("destination", content, style, options, cover)
            return self.engine.frame(Surface.LCD, "playlist", style, state, music, control)

        _, plain = pixels(frame(PLAYLIST_DEFAULT))
        self.assertTrue(all(plain(x, y) == (255, 0, 0, 255) for x in (0, 98, 195) for y in (0, 98, 195)))
        _, custom = pixels(frame(replace(PLAYLIST_DEFAULT, symbol_color="#00ff00")))
        self.assertNotEqual(custom(98, 195), (255, 0, 0, 255))

    def test_paused_stopped_empty_unavailable_and_custom_fallback(self):
        paused = replace(PLAYING, playback=Playback.PAUSED)
        stopped = replace(paused, playback=Playback.STOPPED)
        empty = replace(stopped, track=Track(), position_base_us=0)
        self.assertIs(music_state(paused, True), MusicState.PAUSED)
        self.assertIs(music_state(stopped, True), MusicState.STOPPED)
        self.assertIs(music_state(empty, True), MusicState.EMPTY)
        self.assertIs(music_state(PLAYING, False), MusicState.UNAVAILABLE)
        own = self.engine.import_image(SPLIT)
        style = replace(PLAY_DEFAULT, no_music=ImageLayer(own, crop=True))
        _, fallback = pixels(self.frame(empty, style, MusicState.EMPTY))
        self.assertEqual(fallback(22, 22), (255, 0, 0, 255))
        _, unavailable = pixels(self.frame(empty, style, MusicState.UNAVAILABLE))
        self.assertNotEqual(unavailable(22, 22), fallback(22, 22))
        self.assertIs(play_frame(paused, MusicState.PAUSED, style, cover=self.split).cover, self.split)
        self.assertEqual(play_frame(paused, MusicState.PAUSED, style).title, TRACK.title)

    def test_progress_clamps_and_quantizes_shared_position_and_caches_same_frame(self):
        style = replace(PLAY_DEFAULT, play=replace(PLAY_DEFAULT.play, show_progress=True, show_artist=True))
        position = PLAYING.position_at(30)
        a = self.frame(PLAYING, style, position=position)
        b = self.frame(PLAYING, style, position=position + 1)
        self.assertIs(a, b)
        self.assertEqual(play_frame(PLAYING, MusicState.PLAYING, style, position).progress, 34)
        paused = replace(PLAYING, playback=Playback.PAUSED, position_base_us=position)
        self.assertEqual(paused.position_at(100), position)
        self.assertEqual(play_frame(paused, MusicState.PAUSED, style, 1_000_000_000).progress, PROGRESS_STEPS)
        self.assertEqual(play_frame(PLAYING, MusicState.PLAYING, style, 0).progress, 0)
        invalid = replace(PLAYING, track=Track.read({"mpris:length": -2}))
        self.assertIsNone(play_frame(invalid, MusicState.PLAYING, style, position).progress)
        self.assertIsNone(play_frame(PLAYING, MusicState.STOPPED, style, position).progress)
        text = replace(PLAYING, track=replace(TRACK, title=TRACK.title * 100))
        self.assertEqual(len(play_frame(text, MusicState.PLAYING, style).title), 256)
        self.assertNotEqual(self.frame(text, style), self.frame(text, replace(style, play=replace(style.play, show_artist=False))))

    def test_prior_style_stays_in_effect_and_style_only_mode_does_not_erase_layers(self):
        current = read_settings({}, PLAYPAUSE)
        self.assertIsNone(current.appearance)
        self.assertEqual(PLAY_DEFAULT.background_mode, "cover")
        asset = "a" * 64
        incoming = {"schemaVersion": 1, "debugLogging": True, "revision": 4, "visual": {
            "schemaVersion": 1, "backgroundMode": "gradient", "background": {"asset": asset},
            "symbolSize": 67, "text": "Texto legado", "noMusic": {"asset": asset}}}
        normalized = read_settings(incoming, PLAYPAUSE).to_host()
        self.assertTrue(normalized["debugLogging"])
        self.assertEqual(normalized["revision"], 4)
        self.assertEqual(normalized["visual"]["backgroundMode"], "gradient")
        self.assertEqual(normalized["visual"]["background"]["asset"], asset)
        self.assertEqual(normalized["visual"]["noMusic"]["asset"], asset)
        self.assertEqual(normalized["visual"]["text"], "Texto legado")
        self.assertEqual(Appearance.read(normalized["visual"], playpause=True).symbol_size, 67)


class CoverLoading(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / "great-spotify" / "mpris-covers"
        self.root.mkdir(parents=True)

    def test_scope_and_local_decode_reject_links_and_nonraster(self):
        path = self.root / "good.png"
        path.write_bytes(png_bytes(decode_image(SPLIT)))
        source = cover_source(path.as_uri(), self.root)
        cover = load_artwork(source, self.root, Gio.Cancellable())
        self.assertFalse(cover.intact)
        self.assertLessEqual(cover.surface.get_width(), COVER_EDGE)
        for uri in ("https://localhost/image/" + "a" * 40,
                    "https://i.scdn.co@evil.invalid/image/" + "a" * 40,
                    "https://i.scdn.co:444/image/" + "a" * 40,
                    "https://i.scdn.co/image/" + "a" * 40 + "?arbitrario=1",
                    "file:///etc/passwd", "file://localhost" + str(path), path.as_uri().replace("good", "../good"),
                    ""):
            with self.subTest(uri=uri):
                self.assertIsNone(cover_source(uri, self.root))
        sibling = self.root.parent / "fora.png"
        sibling.write_bytes(path.read_bytes())
        symbolic, hardened = self.root / "simb.png", self.root / "hard.png"
        os.link(sibling, hardened)
        links = [hardened]
        try:
            symbolic.symlink_to(sibling)
        except OSError as error:
            if getattr(error, "winerror", None) != 1314:
                raise
            # Sem privilégio de criar symlinks, exercitar rejeição de reparse points
            # no teste Windows isolado. A leitura de hardlink continua obrigatória.
        else:
            links.append(symbolic)
        for link in links:
            with self.assertRaises((OSError, ValueError)):
                load_artwork(cover_source(link.as_uri(), self.root), self.root, Gio.Cancellable())
        path.write_bytes(SPLIT)
        with self.assertRaises(ValueError):
            load_artwork(source, self.root, Gio.Cancellable())

    def test_remote_restricts_origin_and_refuses_private_resolution(self):
        url = "https://i.scdn.co/image/" + "a" * 40
        source = cover_source(url, self.root)
        self.assertEqual(source.address, url)
        self.assertFalse(source.local)
        with patch("great_spotify.artwork.Gio.Resolver.get_default") as resolver:
            resolver.return_value.lookup_by_name.return_value = [
                Gio.InetAddress.new_from_string("8.8.8.8"), Gio.InetAddress.new_from_string("127.0.0.1")]
            with self.assertRaises(ValueError):
                _public_addresses("i.scdn.co", Gio.Cancellable())
        with patch("great_spotify.artwork._read_https", return_value=png_bytes(decode_image(SPLIT))):
            self.assertTrue(load_artwork(source, self.root, Gio.Cancellable()).intact)

    @unittest.skipUnless(os.name == "posix", "Cache Firefox MPRIS e donos POSIX")
    def test_browser_thumbnail_is_intact_and_limited_to_the_known_cache(self):
        config = self.root.parent.parent / "config"
        cache = config / "mozilla/firefox/firefox-mpris"
        cache.mkdir(parents=True)
        thumb = cache / "2251_1.png"
        thumb.write_bytes(png_bytes(decode_image(SPLIT)))
        with patch.dict(os.environ, {"XDG_CONFIG_HOME": str(config)}):
            source = cover_source(thumb.as_uri(), self.root)
            self.assertTrue(load_artwork(source, self.root, Gio.Cancellable()).intact)
            self.assertIsNone(cover_source(cache.joinpath("profile.png").as_uri(), self.root))
            self.assertIsNone(cover_source(cache.joinpath("../2251_1.png").as_uri(), self.root))
            link = thumb.with_name("2251_2.png")
            link.symlink_to(thumb)
            with self.assertRaises(OSError):
                load_artwork(cover_source(link.as_uri(), self.root), self.root, Gio.Cancellable())
            original = config.rename(config.with_name("real-config"))
            config.symlink_to(original, target_is_directory=True)
            with self.assertRaises(OSError):
                load_artwork(source, self.root, Gio.Cancellable())

    def test_async_deduplication_obsolete_results_failure_and_cancellation(self):
        started, released, completion = threading.Event(), threading.Event(), threading.Event()
        self.addCleanup(released.set)
        deliveries, loads = [], []
        sample = sample_cover()

        def load(source, directory, cancel):
            loads.append((source.address, cancel))
            if source.address == "velha.png":
                started.set()
                released.wait(3)
            if source.address == "falha.png":
                raise OSError("rede indisponível")
            return sample

        def queue(callback, *args):
            deliveries.append((callback, args))
            completion.set()

        service = Artwork(self.root, load)
        service.on_change = Mock()

        def flush():
            self.assertTrue(completion.wait(3))
            completion.clear()
            callback, args = deliveries.pop(0)
            callback(*args)

        with patch("great_spotify.artwork.GLib.idle_add", side_effect=queue):
            old, new, fail = ((self.root / name).as_uri() for name in ("velha.png", "nova.png", "falha.png"))
            service.request(old)
            self.assertTrue(started.wait(3))
            service.request(old)
            self.assertEqual(len(loads), 1)
            service.request(new)
            self.assertTrue(loads[0][1].is_cancelled())
            self.assertIsNone(service.current())
            released.set()
            flush()
            service.on_change.assert_not_called()
            flush()
            self.assertIs(service.current(), sample)
            service.request(new)
            self.assertEqual(len(loads), 2)
            service.request(fail)
            self.assertIsNone(service.current())
            flush()
            service.request(fail)
            self.assertIsNone(service.current())
            self.assertEqual(len(loads), 3)
            service.request(new)
            self.assertIs(service.current(), sample)
            service.request()
            self.assertIsNone(service.current())


class PlayPauseProtocol(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.sent = []
        self.media = Mock(available=True, state=PLAYING)
        self.media.position_us.return_value = PLAYING.position_base_us
        self.art = Mock()
        self.art.current.return_value = None
        self.host = HostSession(load_manifest(), lambda packet: self.sent.append(packet) or True,
                                visual=VisualEngine(AssetStore(Path(temp.name))), media=self.media,
                                lcd_enabled=True, artwork=self.art)
        self.host.open("greatspotify")
        self.send("deviceDidConnect", device="dock",
                  deviceInfo={"name": "Ulanzi D200X", "type": 0, "size": {"columns": 5, "rows": 3}})

    def send(self, event, context="lcd", **fields):
        self.host.receive(json.dumps({"event": event, "context": context, "action": PLAYPAUSE, **fields}).encode())

    def settings(self, mode, revision=0, progress=False):
        return {"schemaVersion": 1, "revision": revision, "visual": {
            "schemaVersion": 1, "backgroundMode": mode, "showProgress": progress}}

    def show(self, context, column, row, **settings):
        self.send("willAppear", context, device="dock", payload={"controller": "Keypad", "width": 196,
                  "height": 196, "coordinates": {"column": column, "row": row}, "settings": settings})

    def images(self, context="lcd"):
        return [packet["payload"]["image"] for packet in self.sent
                if packet["event"] == "setImage" and packet["context"] == context]

    def preview(self, state="actual"):
        self.send("sendToPlugin", payload={"command": "visual-preview", "request": 1, "visual": None, "state": state})

    def test_actual_preview_before_appearance_and_lifecycle_of_cover_demand(self):
        self.send("propertyInspectorDidAppear")
        self.preview()
        actual = self.sent[-1]
        self.assertEqual(actual["payload"]["visualPreview"]["state"], MusicState.PLAYING.value)
        self.art.request.assert_called_with(TRACK.art_url)
        self.send("propertyInspectorDidDisappear")
        self.art.request.assert_called_with("")
        self.show("lcd", 1, 0)
        self.show("other", 2, 1)
        self.art.request.assert_called_with(TRACK.art_url)
        self.send("didReceiveSettings", payload={"settings": self.settings("solid", 1)})
        self.art.request.assert_called_with(TRACK.art_url)
        self.send("willDisappear", "other")
        self.art.request.assert_called_with("")
        self.show("physical", 2, 3)
        self.show("ambiguous", 0, 0)
        self.art.request.assert_called_with("")
        self.assertEqual(self.images("physical") + self.images("ambiguous"), [])

    def test_timer_one_per_process_quantized_paused_seek_track_change_and_cleanup(self):
        with patch("great_spotify.runtime.GLib.timeout_add", return_value=42) as add, \
             patch("great_spotify.runtime.GLib.source_remove") as remove:
            self.show("lcd", 1, 0, **self.settings("cover", progress=True))
            self.show("other", 2, 1, **self.settings("transparent", progress=True))
            self.show("physical", 2, 3, **self.settings("cover", progress=True))
            add.assert_called_once_with(PROGRESS_MS, self.host._progress_tick)
            self.host._progress_tick()
            self.assertEqual(len(self.images()), 1)
            self.media.position_us.return_value = 30_000_000
            self.host._progress_tick()
            self.assertEqual(len(self.images()), 2)
            self.media.state = replace(PLAYING, playback=Playback.PAUSED)
            self.host._media_changed(self.media.state)
            self.assertEqual(len(self.images()), 3)
            remove.assert_called_once_with(42)
            self.media.position_us.return_value = 90_000_000
            self.host._media_changed(self.media.state)
            self.assertEqual(len(self.images()), 4)
            self.media.state = replace(PLAYING, track=replace(TRACK, title="Nova faixa", art_url="file:///fixture/nova.png"))
            self.media.position_us.return_value = 0
            self.host._media_changed(self.media.state)
            self.assertEqual(len(self.images()), 5)
            self.art.request.assert_called_with("file:///fixture/nova.png")
            self.send("willDisappear", "lcd")
            self.send("willDisappear", "other")
            self.art.request.assert_called_with("")
            self.assertEqual(remove.call_count, 2)
            self.assertEqual(self.images("physical"), [])
