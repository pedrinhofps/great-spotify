"""Fila Windows até a fronteira de SetValue, sem processo Spotify."""
import asyncio
from collections import deque
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from great_spotify.controls import PlaybackControls
from great_spotify.services import CommandResult as R
from great_spotify.settings import ACTION_PREFIX, read_settings
from great_spotify.windows_local_volume import LocalVolume
from great_spotify.windows_media import WindowsMedia
from scripts.windows_display_lab import until


class LocalDelta(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        root = TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.level = .20
        self.writes = []
        self.transient = deque()

        def access(expected=None, target=None, valid=None):
            if expected is None:
                return 1, self.transient.popleft() if self.transient else self.level
            if expected != (1, self.level) or not valid():
                return False
            self.writes.append(target)
            if len(self.writes) == 1:
                self.transient.extend((.18, .15, .16))
            self.level = target
            return True

        self.slider = LocalVolume(access, Path(root.name))
        self.addAsyncCleanup(self.slider.aclose)
        self.slider.sync(True)
        await until(lambda: self.slider.available)
        self.queue = PlaybackControls(WindowsMedia(None), None, volume=self.slider)
        self.queue.open()
        self.addCleanup(self.queue.close)

    def submit(self, action, step, ticks=0, **raw):
        key = ACTION_PREFIX + action
        cfg = read_settings(dict(schemaVersion=2, volumeStep=step, volumeMethod="internal", **raw), key)
        result = asyncio.get_running_loop().create_future()
        self.queue.submit(key, cfg, result.set_result, ticks=ticks)
        return result

    async def test_descending_settles_and_alternates(self):
        for step, target in ((5, .15), (1, .19), (10, .10), (20, .0)):
            self.assertEqual(await self.submit("volumedown", step, volumeLimit=0), R.CONFIRMED)
            self.assertEqual(self.writes[-1], target)
            self.assertEqual(await self.submit("volumeup", step), R.CONFIRMED)
            self.assertEqual(self.writes[-1], .20)
        self.assertEqual(len(self.writes), 8)
        results = await asyncio.gather(
            self.submit("volumedown", 5, 4, volumeLimit=9),
            self.submit("volumeup", 3, 3, volumeLimit=17),
            self.submit("volumedown", 2, 2),
        )
        self.assertEqual(results, [R.CONFIRMED] * 3)
        self.assertEqual(self.writes[8:], [.13])
        self.assertEqual(await self.submit("volumedown", 5, volumeLimit=13), R.AT_LIMIT)
        self.assertIn("Sem envio", self.slider.message)
        self.assertEqual(len(self.writes), 9)
