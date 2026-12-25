"""O produto bloqueia volume. Slider é apenas um provedor de laboratório."""
import asyncio
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock

from great_spotify.mpris_state import MediaState
from great_spotify.runtime import load_manifest
from great_spotify.services import CommandResult as R
from great_spotify.settings import ACTION_PREFIX, MuteOptions, RestoreMode, read_settings
from great_spotify.volume_memory import VolumeMemory
from great_spotify.windows_media import WindowsMedia
from great_spotify.windows_runtime import WindowsRuntime


class Slider:
    available = True
    target_generation = 1

    def __init__(self, root, level=.4):
        self.memory = VolumeMemory(root)
        self.level = level
        self.history = []
        self.accept = lambda requested: requested

    @property
    def state(self):
        return MediaState(volume=self.level, muted=self.level == 0)

    def batch_delay(self):
        return 0

    def submit_batch(self, generation, options, stepped, current, finish):
        if generation != self.target_generation or not current():
            finish(R.STALE)
            return
        if isinstance(options, MuteOptions):
            if self.level:
                target = 0.
            else:
                target = options.fixed_volume / 100 if options.mode is RestoreMode.FIXED else self.memory.read()
                if target is None:
                    finish(R.NO_MEMORY)
                    return
        else:
            target = stepped(self.level)
        if target == self.level:
            finish(R.AT_LIMIT)
            return
        before = self.level
        self.history.append(target)
        self.level = self.accept(target)
        if not self.level and before:
            self.memory.write(before)
        finish(R.CONFIRMED if self.state.volume == target else R.UNCONFIRMED)


class Volume(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.media = WindowsMedia(None)
        self.media.set_volume = Mock(side_effect=AssertionError("GSMTC não controla volume"))
        self.open(None)

    def open(self, slider):
        self.runtime = WindowsRuntime(self.media, load_manifest(), None, volume=slider)
        self.queue = self.runtime.controls
        self.queue.open()
        self.addCleanup(self.queue.close)

    def submit(self, action, ticks=0, **raw):
        key = ACTION_PREFIX + action
        settings = read_settings(dict(raw, schemaVersion=2), key)
        self.assertNotIn("volumeMethod", settings.to_host())
        result = asyncio.get_running_loop().create_future()
        self.queue.submit(key, settings, result.set_result, ticks=ticks)
        return result

    async def test_real_default_blocks_both_legacy_methods_offline(self):
        self.assertIsNone(self.runtime.web)
        for method in ("mixer", "internal", None, "invalid"):
            for action in ("volumeup", "volumedown", "mute"):
                for ticks in (0, 100):
                    self.assertEqual(await self.submit(action, ticks, volumeMethod=method), R.UNAVAILABLE)
        self.assertFalse(self.queue._pending)
        self.media.set_volume.assert_not_called()

    async def test_legacy_steps_and_limits(self):
        for step in range(1, 101):
            raw = dict(schemaVersion=2, volumeStep=step, volumeLimit=87, volumeMethod="mixer")
            migrated = read_settings(raw, ACTION_PREFIX+"volumeup").to_host()
            self.assertEqual((migrated["volumeStep"], migrated["volumeLimit"]), (step, 87))
            self.assertNotIn("volumeMethod", migrated)

    async def test_synthetic_rounding_is_not_confirmation(self):
        slider = Slider(self.root)
        self.open(slider)
        slider.accept = lambda requested: round(requested, 1)
        self.assertEqual(await self.submit("volumedown", volumeStep=1), R.UNCONFIRMED)
        self.assertEqual(slider.state.volume, .4)
        self.assertEqual(await self.submit("volumedown", volumeStep=10), R.CONFIRMED)
        self.assertEqual(slider.state.volume, .3)

    async def test_synthetic_external_restart_mute_fixed_and_memory(self):
        slider = Slider(self.root)
        self.open(slider)
        slider.level = .27
        self.assertEqual(await self.submit("mute"), R.CONFIRMED)
        self.queue.close()
        slider = Slider(self.root, 0.)
        self.open(slider)
        self.assertEqual(await self.submit("mute"), R.CONFIRMED)
        self.assertEqual(slider.level, .27)
        await self.submit("mute")
        await self.submit("mute", restoreMode="fixed", restoreVolume=19)
        self.assertEqual(slider.level, .19)

    async def test_synthetic_rapid_order_and_limits(self):
        slider = Slider(self.root)
        self.open(slider)
        results = [self.submit("volumeup", 100, volumeStep=2, volumeLimit=80),
                   self.submit("volumedown", 3, volumeStep=5, volumeLimit=10),
                   self.submit("volumeup", 1, volumeStep=1)]
        self.assertEqual(await asyncio.gather(*results), [R.CONFIRMED]*3)
        self.assertEqual(slider.history, [.66])
        await self.submit("volumedown", 100, volumeLimit=13)
        self.assertEqual(slider.level, .13)

    async def test_synthetic_restart_drops_stale_batch(self):
        slider = Slider(self.root)
        self.open(slider)
        result = self.submit("volumeup", 10)
        slider.target_generation += 1
        self.assertEqual(await result, R.STALE)
        self.assertFalse(slider.history)
        self.assertEqual(await self.submit("volumeup"), R.CONFIRMED)
