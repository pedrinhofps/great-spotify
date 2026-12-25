"""Fila comum, notificações, persistência e compositor com mixer simulado."""
import asyncio
from ctypes import c_float
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from great_spotify.controls import PlaybackControls
from great_spotify.render import VisualEngine
from great_spotify.runtime import load_manifest
from great_spotify.services import CommandResult as R
from great_spotify.settings import ACTION_PREFIX, read_settings
from great_spotify.visual_assets import AssetStore
from great_spotify.windows_audio_state import Sample
from great_spotify.windows_media import WindowsMedia
from great_spotify.windows_runtime import WindowsRuntime
from great_spotify.windows_volume import WindowsVolume
from test_windows_audio import KEY
from test_host_portable import DIAL, KEY as LCD, message


class Mixer:
    def __init__(self):
        self.sample = Sample(KEY, .4, False)
        self.history = []
        self.error = self.race = False

    def start(self, notify):
        self.notify = notify

    def close(self):
        self.notify = None

    def scan(self):
        if self.error:
            raise OSError()
        return self.sample

    def write(self, expected, field, value):
        if self.race:
            self.race(self)
            self.race = None
        if self.sample != expected:
            return False
        self.history.append((field, value))
        self.sample = replace(self.sample, **{field: value})
        return True


class Volume(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.native = Mixer()
        self.media = WindowsMedia(None)
        self.restart()

    def restart(self):
        if hasattr(self, "volume"):
            self.queue.close()
            self.volume.close()
        self.volume = WindowsVolume(self.native, self.root)
        self.volume.start()
        self.addCleanup(self.volume.close)
        self.queue = PlaybackControls(self.media, None, volume=self.volume)
        self.queue.open()
        self.addCleanup(self.queue.close)

    def submit(self, kind="volumeup", **options):
        future = asyncio.get_running_loop().create_future()
        action = ACTION_PREFIX + kind
        settings = read_settings(dict(schemaVersion=2, **options), action)
        self.queue.submit(action, settings, future.set_result)
        return future

    async def test_limits(self):
        for kind, start, step, limit, expected in (
                ("volumeup", .4, 8, 100, .48), ("volumedown", .4, 5, 0, .35),
                ("volumeup", .78, 8, 80, .8), ("volumedown", .12, 5, 10, .1),
                ("volumeup", .92, 8, 80, .92), ("volumedown", .08, 5, 10, .08),
                ("volumeup", 0, 100, 100, 1), ("volumedown", 1, 100, 0, 0)):
            self.native.sample = Sample(KEY, start, False)
            result = await self.submit(kind, volumeStep=step, volumeLimit=limit)
            self.assertEqual(result, R.AT_LIMIT if start == expected else R.CONFIRMED)
            self.assertAlmostEqual(self.volume.level, expected)

    async def test_exact_zero_from_float32(self):
        self.native.sample = Sample(KEY, c_float(.1).value, False)
        self.assertEqual(await self.submit("volumedown", volumeStep=10), R.CONFIRMED)
        self.assertEqual(self.volume.level, 0)
        self.assertEqual(await self.submit("mute"), R.CONFIRMED)
        self.assertEqual(self.volume.level, c_float(.1).value)

    async def test_bursts(self):
        for kind in ("volumeup", "volumedown"):
            for n in (1, 3, 10, 50, 100):
                up = kind == "volumeup"
                self.native.sample = Sample(KEY, 0. if up else 1., False)
                self.native.history.clear()
                results = await asyncio.gather(*(self.submit(kind, volumeStep=1) for _ in range(n)))
                self.assertEqual(results, [R.CONFIRMED] * n)
                self.assertAlmostEqual(self.volume.level, n / 100 if up else 1 - n / 100)
                self.assertEqual(len(self.native.history), 1)

    async def test_mixed_limits_and_mute(self):
        results = await asyncio.gather(self.submit(volumeStep=8, volumeLimit=45),
                                       self.submit(volumeStep=12, volumeLimit=80),
                                       self.submit("mute"), self.submit("volumedown", volumeStep=5),
                                       self.submit(volumeStep=1), self.submit("mute"))
        self.assertEqual(results, [R.CONFIRMED] * 6)
        self.assertAlmostEqual(self.volume.level, .53)
        self.assertFalse(self.volume.muted)

    async def test_alternation(self):
        pairs = [self.submit(kind, volumeStep=1) for _ in range(50) for kind in ("volumeup", "volumedown")]
        self.assertEqual(await asyncio.gather(*pairs), [R.CONFIRMED] * 100)
        self.assertAlmostEqual(self.volume.level, .4)
        self.assertEqual(len(self.native.history), 100)

    async def test_bounded_and_cancelled(self):
        batch = [self.submit() for _ in range(257)]
        self.assertEqual(await batch.pop(), R.QUEUE_FULL)
        self.queue.close()
        self.assertEqual(await asyncio.gather(*batch), [R.CANCELLED] * 256)
        self.assertFalse(self.native.history)

    async def test_pid_reused(self):
        batch = [self.submit() for _ in range(10)]
        self.native.sample = replace(self.native.sample, target=replace(KEY, created=987))
        self.assertEqual(await asyncio.gather(*batch), [R.STALE] * 10)
        self.assertFalse(self.native.history)

    async def test_session_switch_inside_write(self):
        def switch(mixer):
            mixer.sample = replace(mixer.sample, target=replace(KEY, instance="new"))
        self.native.race = switch
        self.assertEqual(await asyncio.gather(self.submit(), self.submit("mute")), [R.STALE] * 2)
        self.assertFalse(self.native.history)

    async def test_external_race_rebases_next(self):
        self.native.race = lambda m: setattr(m, "sample", Sample(KEY, .75, False))
        self.assertEqual(await asyncio.gather(self.submit(), self.submit("volumedown")),
                         [R.UNCONFIRMED, R.CONFIRMED])
        self.assertAlmostEqual(self.volume.level, .65)
        self.assertEqual(len(self.native.history), 1)

    async def test_recovery(self):
        self.native.error = True
        self.assertEqual(await self.submit(), R.STALE)
        self.assertEqual(await self.submit(), R.UNAVAILABLE)
        self.assertTrue(self.volume.retry)
        self.native.error = False
        self.volume.retry.cancel()
        self.volume._connect()
        self.assertEqual(await self.submit(), R.CONFIRMED)

    async def test_fixed_while_muted(self):
        self.native.sample = Sample(KEY, .93, True)
        self.assertEqual(await self.submit("mute", restoreMode="fixed", restoreVolume=15), R.CONFIRMED)
        self.assertEqual(self.native.history, [("level", c_float(.15).value), ("muted", False)])

    async def test_failed_fixed_never_opens(self):
        self.native.sample = Sample(KEY, .93, True)
        self.native.race = lambda m: setattr(m, "sample", Sample(KEY, .8, True))
        self.assertEqual(await self.submit("mute", restoreMode="fixed", restoreVolume=15), R.UNCONFIRMED)
        self.assertTrue(self.volume.muted)
        self.assertFalse(self.native.history)

    async def test_external_while_muted_and_restart(self):
        self.assertEqual(await self.submit("mute"), R.CONFIRMED)
        self.native.sample = Sample(replace(KEY, instance="new"), .31415927, True)
        self.restart()
        self.assertEqual(await self.submit("mute"), R.CONFIRMED)
        self.assertEqual(self.volume.level, .31415927)
        self.assertEqual(self.native.history, [("muted", True), ("muted", False)])

    async def test_zero_positive_precision_and_persistence(self):
        level = c_float(.432198765).value
        self.native.sample = Sample(KEY, level, False)
        await self.submit("mute")
        self.native.sample = Sample(KEY, 0., True)
        self.restart()
        self.assertEqual(await self.submit("mute"), R.CONFIRMED)
        self.assertEqual(self.volume.level, level)
        self.assertFalse(self.volume.muted)

    async def test_zero_without_mute(self):
        self.native.sample = Sample(KEY, 0., False)
        self.assertEqual(await self.submit("mute"), R.CONFIRMED)
        self.assertAlmostEqual(self.volume.level, .4)
        self.assertEqual(len(self.native.history), 1)

    async def test_no_transfer_between_outputs(self):
        await self.submit("mute")
        self.native.sample = Sample(replace(KEY, output="BT"), 0., True)
        self.volume._read()
        self.assertEqual(await self.submit("mute"), R.NO_MEMORY)
        self.assertTrue(self.volume.muted)

    async def test_duplicated_late_events(self):
        events = []
        self.volume.subscribe_volume(lambda: events.append(self.volume.state))
        self.native.sample = Sample(KEY, .37, True)
        for _ in range(20):
            self.native.notify()
        await asyncio.sleep(.06)
        self.assertEqual(len(events), 1)
        self.assertTrue(events[0].muted)
        self.assertEqual(events[0].volume, .37)
        self.assertFalse(self.native.history)

    def host(self):
        self.queue.close()
        self.sent = []
        self.visual = VisualEngine(AssetStore(self.root))
        runtime = WindowsRuntime(self.media, load_manifest(), None, volume=self.volume, visual=self.visual)
        host = runtime.session(lambda m: self.sent.append(m) or True)
        self.addCleanup(host.disconnect)
        host.open("fake")
        host.receive(message("deviceDidConnect").encode())
        return host

    async def test_dial_order_and_display(self):
        host = self.host()
        action = ACTION_PREFIX + "mute"
        mapping = {"version": 1}
        for direction, kind, step in (("press", "mute", 1), ("release", "mute", 1),
                                      ("left", "volumedown", 5), ("right", "volumeup", 1)):
            mapping[direction] = dict(action=kind, volumeStep=step)
        for event, ticks in (("willAppear", 0), ("dialRotate", 10), ("dialDown", 0), ("dialDown", 0),
                             ("dialRotate", -3), ("dialUp", 0), ("dialRotate", 1)):
            host.receive(message(event, dict(DIAL, ticks=ticks, settings=dict(encoder=mapping)), action=action).encode())
        for _ in range(8):
            await asyncio.sleep(0)
        self.assertAlmostEqual(self.volume.level, .36)
        self.assertFalse(self.volume.muted)
        self.assertEqual(len(self.native.history), 5)
        self.assertEqual([m["event"] for m in self.sent], ["registerPlugin"])

    async def test_visible_changes_only(self):
        host = self.host()
        for name, mode in (("volumeup", "always"), ("volumedown", "off"), ("mute", "off"), ("next", "off")):
            raw = dict(schemaVersion=2, visual=dict(schemaVersion=1, controls=dict(volumeMode=mode)))
            host.receive(message("willAppear", dict(LCD, settings=raw), action=ACTION_PREFIX + name,
                                 context=name).encode())
        self.sent.clear()
        with patch.object(self.visual, "frame", wraps=self.visual.frame) as frame:
            self.native.sample = Sample(KEY, .5, False)
            self.volume._read()
            self.assertEqual(frame.call_count, 1)
            self.assertEqual(self.sent[-1]["context"], "volumeup")
            self.native.sample = Sample(KEY, .5, True)
            self.volume._read()
            self.assertEqual(frame.call_count, 2)
            self.assertEqual(self.sent[-1]["context"], "mute")
