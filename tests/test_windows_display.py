"""Percurso GSMTC simulado → compositor → protocolo, com relógio controlado."""
import asyncio
from dataclasses import replace
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import threading
import unittest
from unittest.mock import patch

import cairo

from great_spotify.artwork import CACHE_COUNT, decode_cover
from great_spotify.mpris_state import MediaState
from great_spotify.render import VisualEngine
from great_spotify.runtime import load_manifest
from great_spotify.visual_assets import AssetStore, png_bytes
from great_spotify.windows_media import WindowsMedia
from great_spotify.windows_methods import VolumeMethods
from great_spotify.windows_runtime import WindowsRuntime
from scripts.windows_display_lab import dock, event, placement, until
from test_windows_media import Native, Session, WALL, settle, timeline


def picture(seed=0, width=196, height=196):
    surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, width, height)
    cr = cairo.Context(surface)
    cr.set_source_rgba(.2, seed % 255 / 255, .75, .7)
    cr.paint()
    cr.set_source_rgb(.9, .5, .15)
    cr.arc(width / 2, height / 2, 30, 0, 6.29)
    cr.fill()
    return png_bytes(surface)


class Level:
    available = True

    def __init__(self, level):
        self.state = MediaState(volume=level, muted=False)

    def subscribe_volume(self, notify):
        self.notify = notify

    def start(self):
        self.notify()

    def close(self):
        pass

    def set(self, level, muted=False):
        self.state = replace(self.state, volume=level, muted=muted)
        self.notify()


class Display(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.now = 1.
        self.spotify = Session()
        self.spotify.props.Thumbnail = picture()
        self.native = Native(self.spotify)
        self.media = WindowsMedia(self.native, clock=lambda: self.now, wall=WALL.timestamp)
        self.volume = VolumeMethods(lambda: Level(.74), lambda: Level(.32))
        self.engine = VisualEngine(AssetStore(Path(self.temp.name) / "assets"))
        self.runtime = WindowsRuntime(self.media, load_manifest(), None, visual=self.engine, volume=self.volume)
        self.art = self.runtime.artwork
        self.art.RETRIES = (0, .02, .04)
        self.media.start()
        await settle()
        self.sent = []
        self.host = self.runtime.session(lambda message: self.sent.append(message) or True)
        self.host.clock = lambda: self.now
        self.host.open("lab")
        self.send(dock())

    async def asyncTearDown(self):
        self.host.disconnect()
        await self.media.aclose()
        self.assertFalse(self.host.scheduler.handles)
        self.assertFalse(self.art._jobs)
        self.assertFalse(self.art._cache)

    def send(self, packet):
        self.host.receive(json.dumps(packet).encode())

    def images(self, context):
        return [m["payload"]["image"] for m in self.sent
                if m["event"] == "setImage" and m["context"] == context]

    def preview(self, action, context, state="actual", **options):
        self.send(event(action, context, "propertyInspectorDidAppear"))
        self.send(event(action, context, "sendToPlugin", command="visual-preview",
                        request=1, state=state, **options))
        return self.sent[-1]["payload"]["visualPreview"]["image"]

    async def test_shared_decode_and_automatic_wide_pause(self):
        for name, key in (("playpause", "p"), ("widekey", "w"), ("like", "l")):
            self.send(placement(name, key, 2 if name == "like" else 1,
                                visual=dict(schemaVersion=1, backgroundMode="cover")))
        await until(lambda: self.art.current())
        self.assertEqual((self.native.covers, self.art.decoded), (1, 1))
        self.assertIs(self.art.current(self.media.state.track.art_url), self.art.current())
        for status in (4, 5):
            old = [self.images(key)[-1] for key in "pw"]
            self.spotify.info.PlaybackStatus = status
            self.spotify.emit("PlaybackInfo")
            await until(lambda: all(self.images(k)[-1] != img for k, img in zip("pw", old)))
        self.assertEqual(self.native.covers, 1)
        self.assertIsNone(self.host.progress_source)
        self.assertEqual(self.host._like_source(), ("unsupported", None))

    async def test_multiple_players_and_two_wide_contexts(self):
        first, second = Session("firefox.exe", 5), Session("firefox.exe", 4)
        second.props.Title = "Vídeo"
        for index, player in enumerate((first, second)):
            player.props.Thumbnail = picture(80 + index, 320, 180)
        self.native.sessions += (first, second)
        self.native.emit("Sessions")
        await settle()
        self.send(dock("two", "Renomeado"))
        self.send(placement("playpause", "square"))
        self.send(placement("widekey", "video", widePlayerMode="follow"))
        self.send(placement("widekey", "music", device="two", widePlayerMode="preferred", widePreferred="spotify"))
        await until(lambda: self.art.decoded == 2)
        self.assertNotEqual(self.images("video")[-1], self.images("music")[-1])
        self.assertEqual(self.media.display_state("preferred", "firefox", ()).track.title, "Vídeo")
        music = self.images("music")
        self.native.sessions = (self.spotify,)
        self.native.emit("Sessions")
        await until(lambda: self.images("video")[-1] == music[-1])
        self.assertEqual(self.images("music"), music)
        self.assertFalse(first.handlers or second.handlers)
        self.assertFalse(self.native.sent)

    async def test_expired_property_preserves_text_and_handles_restart(self):
        class Incomplete:
            Title = "Vídeo ao vivo"

            @property
            def Thumbnail(self):
                raise OSError()

        self.spotify.props = Incomplete()
        self.spotify.emit("MediaProperties")
        await settle()
        self.send(placement("playpause", "p"))
        await until(lambda: not self.art._jobs)
        self.assertEqual(self.media.state.track.title, Incomplete.Title)
        self.assertFalse(self.art.current())
        before = self.images("p")[-1]
        self.native.sessions = ()
        self.native.emit("Sessions")
        await settle()
        self.assertNotEqual(self.images("p")[-1], before)
        other = Session()
        other.props.Thumbnail = picture(157)
        self.native.sessions = (other,)
        self.native.emit("Sessions")
        await until(lambda: self.art.current())
        self.assertEqual(self.media.state.track.title, other.props.Title)
        self.assertEqual(self.native.connects, 1)

    async def test_missing_then_ready_without_event(self):
        self.spotify.props.Thumbnail = None
        self.spotify.emit("MediaProperties")
        await settle()
        self.send(placement("playpause", "p"))
        await settle()
        self.spotify.props.Thumbnail = picture(220, 180, 320)
        await until(lambda: self.art.decoded == 1)
        self.assertEqual(len(self.images("p")), 2)

    async def test_broken_oversized_and_expired(self):
        self.send(placement("playpause", "p"))
        await until(lambda: self.art.current())
        valid = picture(127)
        for data in (b"bad", valid[:40], valid[:16] + (9000).to_bytes(4, "big") + valid[20:]):
            self.spotify.props.Thumbnail = data
            self.spotify.emit("MediaProperties")
            await settle()
            await until(lambda: not self.art._jobs)
            self.assertIsNone(self.art.current())
        with patch.object(self.native, "cover", side_effect=[OSError(), valid]):
            self.spotify.props.Thumbnail = valid
            self.spotify.emit("MediaProperties")
            await until(lambda: self.art.current())
        self.assertEqual(self.art.decoded, 2)

    async def test_switch_during_decode_and_release(self):
        entered, gate = threading.Event(), threading.Event()
        def blocked(data):
            entered.set()
            gate.wait(2)
            return decode_cover(data)
        with patch("great_spotify.windows_artwork.decode_cover", blocked):
            self.send(placement("playpause", "p"))
            await until(entered.is_set)
            for n in range(12):
                self.spotify.props.Title = f"Faixa {n}"
                self.spotify.props.Thumbnail = picture(n)
                self.spotify.emit("MediaProperties")
                await settle()
            self.assertIsNone(self.art.current())
            gate.set()
            await until(lambda: self.art.current())
            self.assertEqual(self.art.decoded, 1)
            self.assertEqual(png_bytes(self.art.current().surface), png_bytes(decode_cover(picture(11)).surface))
        self.send(event("playpause", "p", "willDisappear"))
        self.assertFalse(self.art._cache)
        self.assertFalse(self.engine._frames.cache_info().currsize)
        self.assertIsNone(self.media._target.cover)

    async def test_registered_windows_grid_uses_device_uuid_not_label(self):
        for n, label in enumerate(("Mesa", "Ulanzi D200 (2)"), 1):
            device = f"33333333-0000-4000-a000-{n:012d}"
            name = f"key{n}"
            self.send(placement("next", name, device=device))
            self.send(placement("next", name+"zero", 0, device))
            self.send(placement("next", name+"physical", 15, device))
            self.send(placement("next", name+"dial", 17, device))
            self.assertFalse(self.images(name))
            self.send(dock(device, label))
            self.assertTrue(self.images(name))
            for suffix in ("zero", "physical", "dial"):
                self.assertFalse(self.images(name+suffix))
            ticket = self.host.image_guard(name)
            bad = dock(device, label)
            bad["deviceInfo"]["size"]["rows"] = 4
            self.send(bad)
            self.assertFalse(ticket())
            self.send(dock(device, label))
            self.assertEqual(len(self.images(name)), 2)

    async def test_reconnect_and_no_demand_without_lcd(self):
        for key, index in (("origin", 0), ("physical", 16)):
            self.send(placement("playpause", key, index))
        self.send(dict(placement("mute", "dial"), payload=dict(controller="Encoder",
                       coordinates=dict(column=1, row=0), width=196, height=196)))
        self.send(dock(name="Renomeado"))
        self.send(placement("playpause", "p"))
        await settle()
        self.assertFalse(self.native.covers)
        self.send(dock())
        await until(lambda: self.art.decoded == 1)
        ticket = self.host.image_guard("p")
        self.send(dict(event="deviceDidDisconnect", device="lab"))
        self.assertFalse(ticket())
        self.assertFalse(self.art._cache)
        before = len(self.images("p"))
        self.send(dock())
        await until(lambda: self.art.decoded == 2)
        self.assertFalse(ticket())
        self.assertGreater(len(self.images("p")), before)
        for key in ("origin", "physical", "dial"):
            self.assertFalse(self.images(key))

    async def test_actual_preview_and_example(self):
        self.send(placement("playpause", "p"))
        await until(lambda: self.art.current())
        for i, mode in enumerate(("cover", "solid", "gradient", "image", "transparent")):
            raw = dict(schemaVersion=1, backgroundMode=mode, symbolColor="#cd98ff",
                       symbolSize=40 + i * 15, font="Noto Sans", showArtist=True, pauseDarken=75)
            self.send(event("playpause", "p", "didReceiveSettings",
                            settings=dict(schemaVersion=1, revision=i + 1, visual=raw)))
            if mode == "cover":
                await until(lambda: self.art.current())
            self.assertEqual(self.preview("playpause", "p", visual=raw), self.images("p")[-1])
            self.assertNotEqual(self.preview("playpause", "p", "playing", visual=raw), self.images("p")[-1])
        self.send(placement("widekey", "w"))
        await until(lambda: self.art.decoded >= 2)
        for i, layout in enumerate(("classic", "compact", "reverse", "metadata", "center")):
            raw = dict(schemaVersion=1, wideLayout=layout, showAlbum=True, showLike=True)
            self.send(event("widekey", "w", "didReceiveSettings",
                            settings=dict(schemaVersion=2, revision=i + 1, visual=raw)))
            self.assertEqual(self.preview("widekey", "w", visual=raw), self.images("w")[-1])

    async def test_progress_seek_live_pause_and_preview_alone(self):
        self.spotify.info.PlaybackStatus = 4
        self.spotify.emit("PlaybackInfo")
        await settle()
        visual = dict(schemaVersion=1, showProgress=True, backgroundMode="solid")
        self.preview("playpause", "p", visual=visual)
        self.assertIsNotNone(self.host.progress_source)
        self.send(placement("playpause", "p", visual=visual))
        self.send(placement("widekey", "w", visual=dict(schemaVersion=1, showCover=False)))
        self.now += 10
        self.host._progress_tick()
        for k in "pw":
            self.assertEqual(len(self.images(k)), 2)
        self.spotify.time = timeline(76, stamp=1)
        self.spotify.emit("TimelineProperties")
        await until(lambda: len(self.images("w")) > 2)
        self.assertEqual(self.media.position_us(), 76000000)
        self.spotify.info.PlaybackStatus = 5
        self.spotify.emit("PlaybackInfo")
        await settle()
        self.now += 10
        self.assertEqual(self.media.position_us(), 76000000)
        self.assertIsNone(self.host.progress_source)
        self.spotify.time = timeline(3, end=0, stamp=2)
        self.spotify.emit("TimelineProperties")
        await settle()
        self.assertIsNone(self.media.state.track.duration_us)
        self.assertFalse(self.native.covers)

    async def test_all_actions_methods_and_modes(self):
        names = [a["UUID"].split(".")[-1] for a in load_manifest()["Actions"]]
        for i, name in enumerate(names, 1):
            self.send(placement(name, name, i, volumeMethod="mixer" if name == "volumedown" else "internal",
                                visual=dict(schemaVersion=1, controls=dict(volumeMode="always", showBar=True))))
        await until(lambda: self.art.current())
        self.assertEqual(sum(bool(self.images(name)) for name in names), 11)
        before = {key: self.images(key) for key in names}
        self.volume.provider("internal").set(.42, True)
        self.assertNotEqual(before["volumeup"], self.images("volumeup"))
        self.assertNotEqual(before["mute"], self.images("mute"))
        self.assertEqual(before["volumedown"], self.images("volumedown"))
        self.spotify.info.IsShuffleActive = True
        for step in (1, 2, 0):
            self.spotify.info.AutoRepeatMode = step
            self.spotify.emit("PlaybackInfo")
            await settle()
        self.assertEqual(len(set(self.images("repeat"))), 3)
        self.assertEqual(len(set(self.images("shuffle"))), 2)
        self.assertEqual(before["next"], self.images("next"))
        self.assertEqual(before["previous"], self.images("previous"))

    async def test_new_reference_same_bytes_reuses_pixels(self):
        self.send(placement("playpause", "p"))
        await until(lambda: self.art.current())
        previous = self.art.current()
        self.spotify.props.Thumbnail = bytes(bytearray(self.spotify.props.Thumbnail))
        self.spotify.emit("MediaProperties")
        await until(lambda: self.art.reused == 1)
        self.assertIs(self.art.current(), previous)
        self.assertEqual(self.art.decoded, 1)

    async def test_ambiguous_second_placement_revokes_pending_image(self):
        self.send(placement("playpause", "p"))
        await until(lambda: self.art.current())
        ticket = self.host.image_guard("p")
        self.send(placement("playpause", "p", 2))
        self.assertFalse(ticket())
        self.assertIsNone(self.host.contexts["p"].placement)
        self.assertFalse(self.art.current())

    async def test_cache_limit_and_playlist_no_network(self):
        for i in range(CACHE_COUNT + 2):
            player = Session(f"video{i}", 4)
            player.props.Thumbnail = picture(i)
            self.native.sessions += (player,)
            self.native.emit("Sessions")
            await settle()
            self.send(dock(str(i)))
            self.send(placement("widekey", str(i), device=str(i), widePlayerMode="preferred",
                                widePreferred=f"app.video{i}"))
        await until(lambda: len(self.art._cache) == CACHE_COUNT)
        self.assertLessEqual(self.art.decoded, CACHE_COUNT)
        self.assertFalse(self.native.sent)
