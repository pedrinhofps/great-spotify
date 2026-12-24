"""Renderização, seleção e entrega simulada da Wide Key."""

from dataclasses import replace
from io import BytesIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import cairo

from great_spotify.artwork import Artwork, ArtworkImage
from great_spotify.mpris import MprisService
from great_spotify.mpris_state import Loop, Playback
from great_spotify.now_playing import sample_cover
from great_spotify.personalization import (
    compatibility, compose_theme, profile, validate_profile,
)
from great_spotify.render import VisualEngine, _blurred_cover, _cover_accent, wide_scroll_distance
from great_spotify.runtime import PLAYPAUSE, WIDE, HostSession, load_manifest
from great_spotify.settings import read_settings
from great_spotify.visual_assets import AssetStore, png_bytes
from great_spotify.wide import DEFAULT_STYLE, WideMotion, WideOptions, WideStyle, advances, example, project

from test_mpris import Clock, INTERFACE, MemoryBus, NEW_OWNER, OWNER, PREFIX, SPOTIFY, properties

FIREFOX = PREFIX + "firefox.lab"


class WideSelection(unittest.TestCase):
    def setUp(self):
        self.bus = MemoryBus()
        self.clock = Clock()
        self.service = MprisService(self.bus, self.clock.schedule, lambda: self.clock.now)
        self.service.start()
        self.addCleanup(self.service.stop)
        self.service.bus_ready()
        self.bus.respond("ListNames", [SPOTIFY, FIREFOX])
        self.bus.respond("GetNameOwner", OWNER)
        self.bus.respond("GetAll", properties(PlaybackStatus="Paused"))
        self.bus.respond("Introspect", INTERFACE)
        self.notify = Mock()

    def start_observation(self):
        cancel = self.service.observe_players(self.notify)
        self.bus.respond("GetNameOwner", NEW_OWNER)
        self.bus.respond("GetAll", properties(), owner=NEW_OWNER)
        return cancel

    def state(self, mode="auto", preferred="", priority=("spotify",)):
        return self.service.display_state(mode, preferred, priority)

    def test_modes_and_control_target(self):
        self.assertEqual(self.bus.count("GetAll"), 1)
        self.start_observation()
        self.assertEqual(self.state().player, SPOTIFY)
        self.assertEqual(self.state(priority=("firefox", "spotify")).player, FIREFOX)
        self.assertEqual(self.state("follow").player, FIREFOX)
        self.assertEqual(self.state("preferred", "firefox").player, FIREFOX)
        self.assertEqual(self.state("preferred", PREFIX + "firefox.lab").player, FIREFOX)
        self.assertEqual(self.state("preferred", "fire").playback, Playback.UNAVAILABLE)
        self.service.next(Mock())
        self.assertEqual(self.bus.history[-1], (OWNER, "Next", ()))
        self.assertEqual(self.bus.count("Introspect"), 1)

    def test_owner_loss_seek_recovery_and_cancel(self):
        cancel = self.start_observation()
        self.service.seeked(NEW_OWNER, 20_000_000)
        self.assertEqual(self.state("follow").position_at(self.clock.now), 20_000_000)
        self.assertEqual(self.service.position_us(), 5_000_000)
        self.bus.disappear(FIREFOX, NEW_OWNER)
        self.assertEqual(self.state("preferred", "firefox").playback, Playback.UNAVAILABLE)
        self.assertEqual(self.state("follow").player, SPOTIFY)
        self.bus.appear(FIREFOX, ":1.44")
        self.bus.respond("GetNameOwner", ":1.44")
        self.bus.respond("GetAll", properties(PlaybackStatus="Paused"), owner=":1.44")
        self.service.seeked(NEW_OWNER, 30_000_000)
        self.assertEqual(self.state("preferred", "firefox").position_at(self.clock.now), 5_000_000)
        cancel()
        self.notify.reset_mock()
        self.bus.emit(owner=":1.44", PlaybackStatus="Playing")
        self.notify.assert_not_called()
        self.assertEqual(self.state("preferred", "firefox").playback, Playback.UNAVAILABLE)

    def test_wide_observer_is_notified_by_selected_player_optional_properties(self):
        self.start_observation()
        self.notify.reset_mock()
        style = WideStyle.read({"schemaVersion": 1, "showVolume": True, "showShuffle": True, "showRepeat": True})
        self.bus.emit(owner=NEW_OWNER, Volume=.72, Shuffle=True, LoopStatus="Playlist")
        self.notify.assert_called_once()
        snapshot = self.state("preferred", "firefox")
        frame = project(snapshot, style, 0)
        self.assertEqual(dict(frame.indicators), {
            "Volume": "Volume 72%", "Shuffle": "Aleat. Lig.", "Repeat": "Repet. Tudo",
        })
        self.assertNotEqual(snapshot.volume, self.service.state.volume)
        self.notify.reset_mock()
        self.bus.emit(owner=NEW_OWNER, Volume=.72, Shuffle=True, LoopStatus="Playlist")
        self.notify.assert_not_called()

    def test_replacement_drops_outstanding_reads(self):
        self.service.observe_players(self.notify)
        self.bus.respond("GetNameOwner", NEW_OWNER)
        self.service.owner_changed(FIREFOX, NEW_OWNER, ":1.45")
        self.bus.respond("GetAll", properties(), owner=NEW_OWNER)
        self.assertEqual(self.state("follow").player, SPOTIFY)
        self.bus.respond("GetNameOwner", ":1.45")
        self.bus.respond("GetAll", properties(), owner=":1.45")
        self.assertEqual(self.state("follow").player, FIREFOX)
        self.service.bus_lost()
        self.assertEqual(self.state().playback, Playback.UNAVAILABLE)
        self.service.bus_ready()
        self.bus.respond("ListNames", [FIREFOX])
        self.bus.respond("GetNameOwner", ":1.30")
        self.bus.respond("GetAll", properties(), owner=":1.30")
        self.assertEqual(self.state().player, FIREFOX)
        self.assertFalse(self.service.available)
        self.clock.advance(35)
        self.assertEqual(self.bus.count("Get"), 0)


class WideRendering(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.engine = VisualEngine(AssetStore(Path(directory.name)))

    def style(self, **fields):
        return WideStyle.read({"schemaVersion": 1, **fields})

    def draw(self, style, state=None, cover=None):
        return self.engine.wide_frame(style, project(state or example("playing"), style, 0, cover))

    def test_native_dimensions_and_cache_and_fallback(self):
        png = self.draw(DEFAULT_STYLE, cover=sample_cover())
        image = cairo.ImageSurface.create_from_png(BytesIO(png))
        self.assertEqual((image.get_width(), image.get_height()), (452, 196))
        self.assertIs(png, self.draw(DEFAULT_STYLE, cover=sample_cover()))
        alternatives = {self.draw(DEFAULT_STYLE, example(name), sample_cover())
                        for name in ("playing", "paused", "empty", "unavailable")}
        self.assertEqual(len(alternatives), 4)

    def test_no_duration_and_independent_time_fields(self):
        state = example("playing")
        live = replace(state, track=replace(state.track, duration_us=None), rate=1.0, position_anchor=1)
        style = self.style(showRemaining=True, showAlbum=True)
        known = project(state, style, 0)
        self.assertEqual((known.elapsed, known.duration, known.remaining), (91, 228, 137))
        untitled = replace(live, track=replace(live.track, title=""))
        self.assertEqual(project(untitled, style, 4).title, "Sem título")
        frame = project(live, style, 4)
        self.assertEqual(frame.elapsed, 94)
        self.assertIsNone(frame.duration)
        self.assertIsNone(frame.progress)
        self.assertIsNone(frame.remaining)
        self.assertTrue(advances(live, style, 4))
        hidden = project(live, self.style(showElapsed=False, showTitle=False, showArtist=False), 4)
        self.assertEqual((hidden.title, hidden.artist, hidden.album), ("", "", ""))
        self.assertIsNone(hidden.elapsed)
        self.assertFalse(advances(live, self.style(showElapsed=False), 4))
        no_position = project(replace(state, position_base_us=None), style, 0)
        self.assertEqual(no_position.duration, 228)
        self.assertIsNone(no_position.elapsed)
        self.assertIsNone(no_position.progress)

    def test_cover_crop_dimming_and_full_screen_preserve_intact_art(self):
        paused = example("paused")
        artwork = sample_cover()
        intact = ArtworkImage(artwork.surface, intact=True)
        transformed = self.style(dimCover=True, wideDim=70, cropCover=True)
        neutral = self.style(cropCover=False)
        self.assertNotEqual(self.draw(transformed, paused, artwork), self.draw(neutral, paused, artwork))
        self.assertEqual(self.draw(transformed, paused, intact), self.draw(neutral, paused, intact))
        full = self.style(backgroundMode="cover", showCover=False)
        solid = self.style(showCover=False)
        self.assertEqual(self.draw(full, cover=intact), self.draw(solid))
        self.assertNotEqual(self.draw(full, cover=artwork), self.draw(solid))
        self.assertIs(self.draw(solid, cover=artwork), self.draw(solid))

    def test_background_modes_and_images(self):
        asset = self.engine.import_image(png_bytes(sample_cover().surface))
        variants = [self.draw(self.style(backgroundMode=mode, showCover=False, background={"asset": asset}))
                    for mode in ("solid", "transparent", "gradient", "image")]
        self.assertEqual(len(set(variants)), 4)
        transparent = cairo.ImageSurface.create_from_png(BytesIO(variants[1]))
        self.assertEqual(bytes(transparent.get_data())[:4], b"\x00" * 4)
        future = WideStyle.read({"schemaVersion": 99})
        self.assertIsNone(future)
        self.assertFalse(read_settings({"schemaVersion": 2, "visual": {"schemaVersion": 99}}, WIDE).visual_compatible)

    def test_profile_round_trip_and_theme(self):
        data = profile("widekey", {"widePlayerMode": "preferred", "widePreferred": "firefox",
                                "visual": self.style(showTitle=False).to_host()}, "all")
        self.assertEqual(validate_profile(data), data)
        self.assertEqual(data["behavior"]["widePreferred"], "firefox")
        self.assertFalse(data["visual"]["showTitle"])
        effective = compose_theme("widekey", data["visual"], {"backgroundColor": "#ffbb77"}, False)
        self.assertEqual(effective["backgroundColor"], "#ffbb77")
        self.assertFalse(effective["showTitle"])
        self.assertEqual(read_settings({}, WIDE).options, WideOptions())


    def test_optional_indicators_follow_the_selected_snapshot(self):
        style = self.style(showVolume=True, showShuffle=True, showRepeat=True)
        state = replace(example("paused"), volume=0, shuffle=False, loop=Loop.ONE)
        frame = project(state, style, 0)
        self.assertEqual(dict(frame.indicators), {
            "Volume": "Volume 0%", "Shuffle": "Aleat. Desl.", "Repeat": "Repet. Faixa",
        })
        other = replace(state, player=FIREFOX, volume=None, shuffle=None, loop=None)
        self.assertFalse(project(other, style, 0).indicators)
        self.assertEqual(dict(project(other, self.style(showRepeat=True, showUnknown=True), 0).indicators),
                         {"Repeat": "Repet. —"})
        self.assertNotEqual(self.draw(style, state), self.draw(style, other))
        self.assertFalse(project(state, DEFAULT_STYLE, 0).indicators)

    def test_blur_and_auto_accent_respect_origin_fallback_and_cache(self):
        cover = sample_cover()
        intact = ArtworkImage(cover.surface, intact=True)
        look = self.style(backgroundMode="blur", wideBlur=85, autoAccent=True, showCover=False)
        png = self.draw(look, cover=cover)
        self.assertNotEqual(png, self.draw(replace(look, blur=15), cover=cover))
        self.assertNotEqual(png, self.draw(replace(look, blur=0), cover=cover))
        self.assertEqual(self.draw(look, cover=intact), self.draw(look))
        self.assertTrue(look.wants_cover)
        self.assertIs(_blurred_cover(cover.surface, 85), _blurred_cover(cover.surface, 85))
        self.assertIsNotNone(_cover_accent(cover.surface))
        self.assertIs(_cover_accent(cover.surface), _cover_accent(cover.surface))
        grey = cairo.ImageSurface(cairo.FORMAT_ARGB32, 80, 80)
        cr = cairo.Context(grey)
        cr.set_source_rgb(.4, .4, .4)
        cr.paint()
        self.assertIsNone(_cover_accent(grey))
        accent = self.style(autoAccent=True, accent="#ffe8a4", showCover=False)
        self.assertEqual(self.draw(accent, cover=ArtworkImage(grey)), self.draw(accent))

    def test_layout_geometry_and_typography(self):
        left = self.style(wideMargin=21, wideGap=11, wideCoverSize=88)
        right = self.style(wideLayout="reverse", wideMargin=21, wideGap=11, wideCoverSize=88)
        self.assertEqual(left.geometry(), ((21, 54, 88), (120, 311)))
        self.assertEqual(right.geometry(), ((343, 54, 88), (21, 311)))
        centered = self.style(wideLayout="center")
        compact = self.style(wideLayout="compact")
        self.assertEqual(centered.geometry(), ((196, 16, 60), (16, 420)))
        self.assertEqual(compact.geometry()[1], (16, 420))
        self.assertFalse(compact.wants_cover)
        cover = sample_cover()
        variants = [left, right, centered, compact, self.style(wideLayout="metadata"),
                    replace(left, cover_radius=0), self.style(wideMargin=21, wideGap=11,
                    wideCoverSize=88, font="DejaVu Serif", wideTitleSize=36, wideTitleColor="#ffd072",
                    wideAlign="right", wideTitleOrder=95, wideText="Edição de verão", wideBarWidth=12,
                    wideBarColor="#bfafff")]
        self.assertEqual(len({self.draw(variant, cover=cover) for variant in variants}), len(variants))
        dense = self.style(wideMargin=40, wideGap=32, wideTitleSize=40, wideArtistSize=40,
                           wideText="夏 🎼", wideLayout="center", showAlbum=True, showVolume=True,
                           showShuffle=True, showRepeat=True, showRemaining=True)
        self.assertEqual(cairo.ImageSurface.create_from_png(BytesIO(self.draw(dense, cover=cover))).get_height(), 196)

    def test_overflow_speed_and_unicode(self):
        state = example("paused")
        song = replace(state, track=replace(state.track, title="Aurora em São Luís · 夜明け ☾ " * 7))
        slow = self.style(wideOverflow="scroll", wideScrollSpeed=16)
        fast = replace(slow, scroll_speed=48)
        frame = project(song, slow, 0)
        distance = wide_scroll_distance(slow, frame)
        self.assertGreater(distance, 100)
        self.assertEqual(wide_scroll_distance(slow, project(state, slow, 0)), 0)
        first, second = WideMotion(), WideMotion()
        first.update(song, slow, 0, 0)
        second.update(song, fast, 0, 0)
        low, moving = first.apply(frame, distance, 2)
        high, _ = second.apply(frame, distance, 2)
        self.assertTrue(moving)
        self.assertEqual((low.scroll, high.scroll), (16, 48))
        self.assertNotEqual(self.engine.wide_frame(slow, low), self.engine.wide_frame(fast, high))
        self.assertNotEqual(self.draw(replace(slow, overflow="clip"), song), self.draw(DEFAULT_STYLE, song))

    def test_transition_restarts_for_new_track_and_cancels_for_new_player_or_style(self):
        style = DEFAULT_STYLE
        state = replace(example("paused"), player=SPOTIFY)
        motion = WideMotion()
        motion.update(state, style, 1000, 0)
        frame = project(state, style, 0)
        self.assertEqual(motion.apply(frame, 0, 0), (frame, False))
        newer = replace(state, track=replace(state.track, track_id="/two"))
        motion.update(newer, style, 1000, 1)
        self.assertEqual(motion.apply(frame, 0, 1.5)[0].opacity, 4)
        newest = replace(newer, track=replace(newer.track, track_id="/three"))
        motion.update(newest, style, 1000, 1.6)
        self.assertEqual(motion.apply(frame, 0, 1.6)[0].opacity, 0)
        motion.update(replace(newest, player=FIREFOX), style, 1000, 1.7)
        self.assertEqual(motion.apply(frame, 0, 1.7), (frame, False))
        self.assertEqual(motion.apply(frame, 0, 3), (frame, False))

    def test_advanced_profile_portability_preserves_scope_and_assets(self):
        asset = self.engine.import_image(png_bytes(sample_cover().surface))
        style = self.style(backgroundMode="image", background={"asset": asset}, wideLayout="reverse",
                           font="DejaVu Serif", wideTitleColor="#ffd072", wideOverflow="scroll",
                           wideScrollSpeed=72, wideText="Gravação ao vivo", showRepeat=True)
        raw = {"wideAnimationMs": 625, "widePreferred": "firefox", "visual": style.to_host()}
        data = profile("widekey", raw, "all")
        self.assertEqual(validate_profile(data), data)
        same, ignored = compatibility(data, "widekey", "all")
        self.assertEqual(same["visual"], style.to_host())
        self.assertEqual(same["wideAnimationMs"], 625)
        self.assertFalse(ignored)
        square, ignored = compatibility(data, "next", "all")
        self.assertEqual(square["visual"]["font"], style.font)
        self.assertEqual(square["visual"]["background"]["asset"], asset)
        self.assertIn("visual.wideLayout", ignored)
        self.assertIn("widePreferred", ignored)
        self.assertIn("wideAnimationMs", ignored)
        self.assertNotIn("wideLayout", square["visual"])
        blurred = replace(style, base=replace(style.base, background_mode="blur")).to_host()
        theme = {"backgroundMode": "transparent", "accent": "#ffddaa", "font": "Sans"}
        effective = compose_theme("widekey", blurred, theme, False, ("font",))
        self.assertEqual(effective["backgroundMode"], "blur")
        self.assertEqual(effective["font"], style.font)
        self.assertEqual(effective["accent"], "#ffddaa")
        self.assertEqual(effective["wideLayout"], "reverse")
        self.assertEqual(compose_theme("widekey", blurred, theme, True)["backgroundMode"], "transparent")


class WideArtwork(unittest.TestCase):
    def test_remote_cover_is_dropped_after_the_last_consumer(self):
        url = "https://i.scdn.co/image/" + "a" * 32
        loader = Mock(return_value=sample_cover())
        service = Artwork(Path("/tmp/gs-cover-fixture"), loader)
        callbacks = []

        def thread(*, target, **_kwargs):
            return SimpleNamespace(start=target)

        with patch("great_spotify.artwork.threading.Thread", side_effect=thread), \
                patch("great_spotify.artwork.GLib.idle_add", side_effect=lambda *args: callbacks.append(args)):
            service.request(url, (url,))
            callback, *args = callbacks.pop()
            callback(*args)
            service.request(additional=(url,))
            self.assertEqual(loader.call_count, 1)
            service.request()
            service.request(url)
            self.assertIsNone(service.current())
            self.assertEqual(loader.call_count, 2)

    def test_one_worker_and_cache_entry_per_url_across_surfaces(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        directory = Path(temp.name)
        first, second = (directory / name for name in ("first.png", "second.png"))
        artwork = sample_cover()
        loader = Mock(return_value=artwork)
        cache = Artwork(directory, loader)
        callbacks = []

        def thread(*, target, **_kwargs):
            return SimpleNamespace(start=target)

        with patch("great_spotify.artwork.threading.Thread", side_effect=thread), \
                patch("great_spotify.artwork.GLib.idle_add", side_effect=lambda *args: callbacks.append(args)):
            cache.request(first.as_uri(), (first.as_uri(), second.as_uri()))
            self.assertEqual(loader.call_count, 1)
            callback, *args = callbacks.pop(0)
            callback(*args)
            self.assertEqual(loader.call_count, 2)
            callback, *args = callbacks.pop(0)
            callback(*args)
            self.assertIs(cache.current(), cache.current(first.as_uri()))
            self.assertIs(cache.current(second.as_uri()), artwork)
            cache.request("", (second.as_uri(),))
            self.assertEqual(loader.call_count, 2)
            self.assertIsNone(cache.current(first.as_uri()))
            cache.request()
            self.assertIsNone(cache.current(second.as_uri()))


class WideProtocol(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.sent = []
        self.art = Mock()
        self.art.current.return_value = None
        self.media = Mock(available=True, state=example("paused"))
        self.media.display_state.return_value = replace(example("paused"), player=SPOTIFY)
        self.media.position_us.return_value = 91_000_000
        self.host = HostSession(load_manifest(), lambda packet: self.sent.append(packet) or True, media=self.media,
                                artwork=self.art, visual=VisualEngine(AssetStore(Path(directory.name))),
                                lcd_enabled=True, clock=lambda: 0)
        self.host.open("greatspotify")
        self.addCleanup(self.host.disconnect)
        self.send("deviceDidConnect", device="dock",
                  deviceInfo={"name": "Ulanzi D200X", "type": 0, "size": {"columns": 5, "rows": 3}})

    def send(self, event, context="wide", action=WIDE, **fields):
        self.host.receive(json.dumps({"event": event, "context": context, "action": action, **fields}).encode())

    def show(self, context, x=3, y=2, width=452, controller="Keypad", device="dock", action=WIDE, settings=None):
        self.send("willAppear", context, action, device=device, payload={
            "controller": controller, "width": width, "height": 196, "coordinates": {"column": x, "row": y},
            "settings": settings or {},
        })

    def test_only_qualified_wide_context_gets_image_and_deduplication(self):
        self.show("encoder", x=2, y=3)
        self.show("wrong-column", x=4)
        self.show("unrecognized", device="other")
        self.show("square", x=1, y=0, width=196)
        self.show("unknown-surface", controller="Encoder")
        self.show("wide")
        self.host._artwork_changed()
        self.host.controls = Mock()
        self.send("keyDown")
        self.host.controls.submit.assert_not_called()
        self.host.controls = None
        images = [message for message in self.sent if message["event"] == "setImage"]
        self.assertEqual([message["context"] for message in images], ["wide"])
        self.send("deviceDidDisconnect", device="dock")
        self.host._artwork_changed()
        self.assertEqual([message for message in self.sent if message["event"] == "setImage"], images)

    def test_wide_on_renamed_dock_requires_registered_grid_and_distinct_surface(self):
        def connect(device, name, kind=0):
            self.send("deviceDidConnect", device=device, deviceInfo={
                "name": name, "type": kind, "size": {"columns": 5, "rows": 3}})

        connect("renamed", "Mesa")
        connect("d200", "Ulanzi D200")
        connect("other", "Ulanzi D200X", kind=1)
        self.show("wide-d200x", device="renamed")
        self.show("wide-d200", device="d200")
        self.show("incompatible", device="other")
        self.show("origin", x=0, y=0, device="renamed")
        self.show("encoder", x=2, y=3, width=196, device="renamed")
        self.show("square", x=1, y=0, width=196, action=PLAYPAUSE, device="renamed")
        self.send("deviceDidDisconnect", device="renamed")
        self.host._artwork_changed()
        connect("renamed", "Atalhos")
        self.assertEqual([p["context"] for p in self.sent if p["event"] == "setImage"],
                         ["wide-d200x", "wide-d200", "wide-d200x"])

    def test_shared_demand_and_preview_without_wide_context(self):
        url = "file:///laboratorio/art.png"
        state = replace(example("paused"), track=replace(example("paused").track, art_url=url))
        self.media.display_state.return_value = self.media.state = state
        self.show("play", x=1, y=0, width=196, action=PLAYPAUSE)
        self.show("wide")
        self.art.request.assert_called_with(url, (url,))
        self.send("willDisappear")
        self.art.request.assert_called_with(url)
        self.send("propertyInspectorDidAppear")
        self.send("sendToPlugin", payload={"command": "visual-preview", "request": 1, "state": "paused"})
        self.assertFalse(self.sent[-1]["payload"]["visualPreview"]["lcd"])
        self.assertEqual(self.sent[-1]["payload"]["visualPreview"]["state"], "Exemplo offline")

    def test_progress_uses_shared_source_with_independent_intervals(self):
        self.media.display_state.return_value = self.media.state = replace(example("playing"), rate=1.0)
        with patch("great_spotify.runtime.GLib.timeout_add", return_value=3) as add, \
                patch("great_spotify.runtime.GLib.source_remove") as remove:
            self.show("play", x=1, y=0, width=196, action=PLAYPAUSE,
                      settings={"visual": {"schemaVersion": 1, "showProgress": True}})
            self.show("first-wide")
            self.show("second-wide", settings={"schemaVersion": 2, "wideIntervalMs": 2000})
            add.assert_called_once()
            self.assertEqual(self.host.wide_deadlines, {("first-wide", False): 1, ("second-wide", False): 2})
            self.send("willDisappear", "first-wide")
            self.assertNotIn(("first-wide", False), self.host.wide_deadlines)
            self.host.disconnect()
            remove.assert_called_once_with(3)


    def test_motion_uses_shared_scheduler_drops_work_when_disabled_or_disconnected(self):
        now = [0]
        self.host.clock = lambda: now[0]
        original = replace(example("paused"), player=SPOTIFY)
        self.media.display_state.return_value = original
        with patch("great_spotify.runtime.GLib.timeout_add", side_effect=(3, 4)) as add, \
                patch("great_spotify.runtime.GLib.source_remove") as remove:
            self.show("wide", settings={"schemaVersion": 2, "wideAnimationMs": 500})
            self.show("wrong", x=0, y=0, settings={"schemaVersion": 2, "wideAnimationMs": 500})
            next_state = replace(original, track=replace(original.track, track_id="/new"))
            self.media.display_state.return_value = next_state
            self.host._wide_changed()
            add.assert_called_once_with(125, self.host._progress_tick)
            self.assertEqual(set(self.host.motion_deadlines), {("wide", False)})
            self.assertTrue(self.host.wide_motion[("wide", False)].transition)
            now[0] = .25
            self.assertTrue(self.host._progress_tick())
            now[0] = .5
            self.assertFalse(self.host._progress_tick())
            self.assertFalse(self.host.motion_deadlines)
            remove.assert_called_once_with(3)
            self.media.display_state.return_value = original
            self.host._wide_changed()
            self.send("deviceDidDisconnect", device="dock")
            self.assertFalse(self.host.wide_motion)
            self.assertFalse(self.host.motion_deadlines)
            self.assertEqual(remove.call_count, 2)


if __name__ == "__main__":
    unittest.main()
