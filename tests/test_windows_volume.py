"""Volume local. Acesso UIA sintético isolado do Spotify pessoal."""
import asyncio
from collections import namedtuple
from contextlib import nullcontext
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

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

    def batch_delay(self, action, options):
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

    async def test_no_provider_blocks_both_legacy_methods_offline(self):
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

    async def local(self):
        from great_spotify.windows_local_volume import LocalVolume
        from scripts.windows_display_lab import until

        def access(expected=None, target=None, valid=None):
            if expected is None:
                return self.sample
            if not valid() or self.sample != expected:
                return False
            self.writes.append(target)
            self.sample = self.sample[0], self.apply(target)
            return True

        slider = LocalVolume(access, self.root)
        self.addAsyncCleanup(slider.aclose)
        self.writes = []
        self.apply = lambda value: value
        self.open(slider)
        slider.sync(True)
        await until(lambda: slider.available)
        return slider

    async def test_synthetic_rounding_is_not_confirmation(self):
        self.sample = 1, .4
        slider = await self.local()
        self.apply = lambda requested: round(requested, 1)
        self.assertEqual(await self.submit("volumedown", volumeStep=1), R.UNCONFIRMED)
        self.assertEqual(slider.state.volume, .4)
        self.assertIn("não confirmado", slider.message)
        self.assertEqual(await self.submit("volumedown", volumeStep=10), R.CONFIRMED)
        self.assertEqual(slider.state.volume, .3)
        self.assertEqual(self.writes, [.39, .3])

    async def test_negative_ticks_count_steps_once_for_either_mapping(self):
        slider = Slider(self.root, .2)
        self.open(slider)
        self.assertEqual(await self.submit("volumedown", -3, volumeStep=5, volumeLimit=0), R.CONFIRMED)
        self.assertEqual(await self.submit("volumedown", -1, volumeStep=5), R.CONFIRMED)
        self.assertEqual(await self.submit("volumedown", -1), R.AT_LIMIT)
        self.assertEqual(await self.submit("volumeup", -2, volumeStep=5), R.CONFIRMED)
        self.assertEqual(slider.history, [.05, 0., .10])

    async def test_short_downward_steps_combine_before_a_rounding_slider(self):
        from scripts.windows_display_lab import until
        Reading = namedtuple("Reading", "key value small_change")
        self.sample = Reading(1, .4, .1)
        slider = await self.local()
        # Em uma escala de 10 p.p., o empate de 35% volta a 40%.
        self.apply = lambda value: int(value * 10 + .5) / 10
        first = self.submit("volumedown", -1, volumeStep=5)
        await asyncio.sleep(.055)
        second = self.submit("volumedown", -1, volumeStep=5)
        self.assertEqual(await asyncio.gather(first, second), [R.CONFIRMED, R.CONFIRMED])
        self.assertEqual(self.writes, [.30])
        self.sample = Reading(1, .3, .1)
        first = self.submit("volumedown", volumeStep=5)
        await until(lambda: len(self.writes) == 2)
        late = self.submit("volumedown", volumeStep=5)
        self.assertEqual(await asyncio.gather(first, late), [R.UNCONFIRMED, R.STALE])
        self.assertEqual(self.writes, [.30, .25])
        self.assertIn("alvo 25.0%, leitura 30.0%", slider.message)
        self.assertIn("10 p.p.", slider.message)
        self.assertLessEqual(len(slider.message), 180)

    @unittest.skipUnless(os.name == "nt", "ABI do Windows")
    def test_range_value_revalidates_and_writes_fraction_once(self):
        from ctypes import c_float
        from great_spotify import windows_slider as uia
        key = (1, 2, 3)
        values = {4: c_float(.20).value, 9: c_float(.10).value}
        with (patch.object(uia, "window", return_value=key),
              patch.object(uia, "slider", return_value=nullcontext("fake")),
              patch.object(uia, "get", side_effect=lambda _, slot, **kw: values[slot]),
              patch.object(uia, "call") as set_value):
            before = uia.access()
            self.assertEqual(before, (key, .20, .10))
            self.assertTrue(uia.access(before, .15, lambda: True))
            self.assertEqual(set_value.call_args.args[:2], ("fake", 3))
            self.assertEqual(set_value.call_args.args[2].value, .15)
            values[4] = .21
            self.assertFalse(uia.access(before, .15, lambda: True))
            set_value.assert_called_once()

    async def test_synthetic_external_restart_mute_fixed_and_memory(self):
        self.sample = 1, .4
        slider = await self.local()
        self.sample = 1, .27
        self.assertEqual(await self.submit("mute"), R.CONFIRMED)
        self.queue.close()
        await slider.aclose()
        slider = await self.local()
        self.assertEqual(await self.submit("mute"), R.CONFIRMED)
        self.assertEqual(slider.state.volume, .27)
        await self.submit("mute")
        await self.submit("mute", restoreMode="fixed", restoreVolume=19)
        self.assertEqual(slider.state.volume, .19)

    async def test_synthetic_rapid_order_and_limits(self):
        self.sample = 1, .4
        await self.local()
        results = [self.submit("volumeup", 100, volumeStep=2, volumeLimit=80),
                   self.submit("volumedown", 3, volumeStep=5, volumeLimit=10),
                   self.submit("volumeup", 1, volumeStep=1)]
        self.assertEqual(await asyncio.gather(*results), [R.CONFIRMED]*3)
        self.assertEqual(self.writes, [.66])
        await self.submit("volumedown", 100, volumeLimit=13)
        self.assertEqual(self.sample, (1, .13))

    async def test_session_switch_unavailable_and_recovery(self):
        from scripts.windows_display_lab import until
        self.sample = 1, .4
        slider = await self.local()
        self.sample = 2, .39
        self.assertEqual(await self.submit("volumeup"), R.STALE)
        self.sample = None
        await until(lambda: not slider.available)
        self.assertEqual(await self.submit("mute"), R.UNAVAILABLE)
        self.assertFalse(self.writes)
        self.sample = 3, .1
        await until(lambda: slider.available)
        self.assertEqual(await self.submit("volumeup", volumeStep=1, volumeMethod="mixer"), R.CONFIRMED)
        self.assertEqual(self.writes, [.11])
        self.assertIsNone(self.runtime.web)
        self.media.set_volume.assert_not_called()

    async def test_dial_and_inspector_without_account(self):
        from scripts.windows_display_lab import until
        from test_host_portable import DIAL, KEY, message
        from great_spotify.render import VisualEngine
        from great_spotify.visual_assets import AssetStore
        self.sample = 1, .2
        slider = await self.local()
        slider.sync(False)
        self.queue.close()
        self.runtime.visual = VisualEngine(AssetStore(self.root))
        packets = []
        host = self.runtime.session(lambda p: packets.append(p) or True)
        self.addCleanup(host.disconnect)
        host.open("test")
        def send(event, raw, name="volumeup", context="dial"):
            host.receive(message(event, raw, context=context, action=ACTION_PREFIX + name).encode())
        send("deviceDidConnect", {})
        send("willAppear", dict(DIAL, settings=dict(schemaVersion=2, volumeStep=5)))
        send("propertyInspectorDidAppear", DIAL)
        await until(lambda: slider.available)
        send("dialRotate", dict(DIAL, ticks=2))
        await until(lambda: slider.state.volume == .3)
        self.assertTrue(any("30%" in p["payload"].get("localVolume", "") for p in packets[1:]))
        self.assertFalse(any(p["event"] == "setImage" for p in packets))
        send("willAppear", dict(KEY, settings=dict(schemaVersion=2, volumeStep=1)), "volumedown", "key")
        send("keyDown", KEY, "volumedown", "key")
        await until(lambda: slider.state.volume == .29)
        self.assertEqual(self.writes, [.3, .29])
        host.disconnect()
        self.assertFalse(slider.demand)

    async def test_synthetic_restart_drops_stale_batch(self):
        slider = Slider(self.root)
        self.open(slider)
        result = self.submit("volumeup", 10)
        slider.target_generation += 1
        self.assertEqual(await result, R.STALE)
        self.assertFalse(slider.history)
        self.assertEqual(await self.submit("volumeup"), R.CONFIRMED)
