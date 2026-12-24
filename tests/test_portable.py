"""Contratos que rodam inclusive em CPython sem GI, Cairo ou D-Bus."""
import asyncio
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from great_spotify import services, storage
from great_spotify.controls import CommandResult
from great_spotify.mpris_state import Capabilities, MediaState, Playback
from great_spotify.scheduling import AsyncScheduler
from great_spotify.settings import ACTION_PREFIX, read_settings
from great_spotify.spotify_models import next_query, spotify_artwork_url


class Core(unittest.TestCase):
    def test_import_without_site(self):
        bundle = Path(services.__file__).resolve().parents[1]
        subprocess.run([sys.executable, "-IS", "-c", """
import sys
import asyncio
before = set(sys.modules)
sys.path.insert(0, sys.argv[1])
from great_spotify import (settings, personalization, playlist_memory, wide, controls,
                           services, storage, scheduling, spotify_catalog, lcd, protocol)
assert not {'gi', 'cairo', 'fcntl', 'dbus', 'winrt'} & (sys.modules.keys() - before)
""", str(bundle)], check=True)

    def test_providers(self):
        self.assertEqual(services.platform("linux").require("media"), "mpris")
        self.assertEqual(services.platform("win32").require("socket"), "websockets")
        self.assertEqual(services.platform("win32").require("media"), "gsmtc")
        self.assertEqual(services.platform("win32").require("volume"), "core-audio")
        for name in ("vault", "http"):
            with self.assertRaises(services.Unavailable):
                services.platform("win32").require(name)
        with self.assertRaises(services.Unavailable):
            services.platform("other")

    def test_incomplete_entry_is_not_ready(self):
        import io
        from contextlib import redirect_stderr
        from great_spotify import __main__ as entry
        with (patch.object(services, "platform", return_value=services.Platform("win32")),
              patch.object(entry, "missing_dependencies") as linux_check,
              redirect_stderr(io.StringIO()) as error):
            self.assertEqual(entry.main(["--diagnostico"]), 1)
            self.assertIn("media", error.getvalue())
            linux_check.assert_not_called()

    def test_capabilities(self):
        self.assertFalse(Capabilities().allows("Volume"))
        self.assertEqual(CommandResult.UNAVAILABLE.value, "Spotify indisponível.")
        state = MediaState(playback=Playback.PLAYING, position_base_us=1000, position_anchor=3, rate=1.)
        self.assertEqual(state.position_at(5), 2001000)

    def test_legacy(self):
        raw = {"schemaVersion": 1, "revision": 5, "visual": {"schemaVersion": 1, "backgroundMode": "gradient"}}
        saved = read_settings(raw, ACTION_PREFIX + "playpause").to_host()
        self.assertEqual(saved["visual"]["backgroundMode"], "gradient")
        self.assertEqual(saved["revision"], 5)

    def test_validators(self):
        with self.assertRaises(ValueError):
            next_query("https://example.org/v1/me", "/me", {})
        self.assertFalse(spotify_artwork_url("file:///private.png"))

    def test_atomic_unicode(self):
        with TemporaryDirectory() as tmp:
            folder = Path(tmp) / "Música ção 夜"
            folder.mkdir()
            path = folder / "config"
            storage.atomic_bytes(path, b"1")
            with storage.locked(folder / ".lock"):
                storage.atomic_bytes(path, b"2")
                storage.sync_directory(folder)
            with storage.read_binary(path) as stream:
                self.assertEqual(stream.read(), b"2")

    @unittest.skipUnless(os.name == "nt", "Windows, LocalAppData e reparse points")
    def test_windows(self):
        with TemporaryDirectory() as tmp, patch.dict(os.environ, {"LOCALAPPDATA": tmp}):
            self.assertEqual(storage.directory("state"), Path(tmp) / "Great Spotify/state")
            path = Path(tmp) / ".lock"
            with storage.locked(path):
                with self.assertRaises(OSError), storage.locked(path):
                    self.fail("lock concorrente")
            with patch.object(Path, "lstat") as stat:
                stat.return_value.st_file_attributes = 0x400
                with self.assertRaises(OSError):
                    storage.read_binary(path)


class Timers(unittest.IsolatedAsyncioTestCase):
    async def test_repeat_and_cancel(self):
        scheduler = AsyncScheduler()
        self.addCleanup(scheduler.close)
        seen = []
        done = asyncio.Event()

        def tick():
            seen.append(1)
            if len(seen) == 2:
                done.set()
                return False
            return True

        scheduler.source_remove(scheduler.idle_add(lambda: seen.append(0)))
        scheduler.timeout_add(1, tick)
        await asyncio.wait_for(done.wait(), 2)
        self.assertEqual(seen, [1, 1])
        self.assertFalse(scheduler.handles)
