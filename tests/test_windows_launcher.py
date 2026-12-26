"""Cópias de runtime descartáveis. Nenhum host, player ou perfil pessoal."""
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from scripts import windows_launcher as launcher


@unittest.skipUnless(sys.platform == "win32", "Cache e supervisão Windows")
class Launcher(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory(prefix="Atualização 音 ")
        self.addCleanup(temp.cleanup)
        self.local = Path(temp.name)
        self.bundle = self.local / "teste.sdPlugin"
        self.cache = self.local / "Great Spotify" / "runtime"
        self.cache.mkdir(parents=True)
        self.lib = self.bundle / "_internal" / "biblioteca.dll"
        self.lib.parent.mkdir(parents=True)
        self.lib.write_bytes(b"original")
        (self.bundle / launcher.EXE).write_bytes(b"placeholder")
        self.expected = launcher.digest(self.bundle)

    def prepare(self):
        return launcher.prepare(self.bundle, self.cache, self.expected)

    def test_reuse_verified_cache_and_repair_changes(self):
        runtime = self.prepare()
        with patch.object(launcher.shutil, "copyfile", side_effect=AssertionError):
            self.assertEqual(self.prepare(), runtime)
        (runtime / launcher.EXE).write_bytes(b"changed")
        (runtime / "extra.dll").write_bytes(b"unknown")
        self.assertEqual(launcher.digest(self.prepare()), self.expected)
        self.assertFalse((runtime / "extra.dll").exists())

    def test_interruption_retry_and_retirement_keep_unrelated_files(self):
        previous = self.prepare()
        profile = self.cache.parent / "config" / "Spotify" / "state"
        profile.parent.mkdir(parents=True)
        profile.write_bytes(b"fixture")
        other = self.cache / "gs-keep"
        other.mkdir()
        self.lib.write_bytes(b"next")
        self.expected = launcher.digest(self.bundle)
        self.lib.write_bytes(b"interrupted")
        with self.assertRaises(ValueError):
            self.prepare()
        self.assertTrue(previous.is_dir())
        self.assertEqual(len(list(self.cache.glob("gs-*.new"))), 1)
        self.lib.write_bytes(b"next")
        current = self.prepare()
        self.assertEqual(launcher.digest(current), self.expected)
        self.assertFalse(previous.exists())
        self.assertFalse(list(self.cache.glob("gs-*.new")))
        self.assertTrue(other.is_dir())
        self.assertEqual(profile.read_bytes(), b"fixture")

    def test_refuse_hardlinks(self):
        outside = self.local / "outside"
        os.link(self.lib, outside)
        with self.assertRaises(OSError):
            self.prepare()
        self.assertEqual(outside.read_bytes(), b"original")

    def test_host_arguments_exclusive_lease_and_absolute_command(self):
        args = ["-port", "8766", "-pluginUUID", launcher.UUID,
                "-registerEvent", "registerPlugin", "-info", "{}"]
        with (patch.dict(os.environ, LOCALAPPDATA=str(self.local)),
              patch.object(launcher, "EXPECTED", self.expected),
              patch.object(launcher, "bind_lifetime") as bind,
              patch.object(launcher.subprocess, "run") as run):
            self.assertEqual(launcher.main(self.bundle, []), 2)
            self.assertEqual(launcher.main(self.bundle, ["-port", "0", *args[2:]]), 2)
            bind.assert_not_called()
            run.return_value.returncode = 0
            self.assertEqual(launcher.main(self.bundle, args), 0)
            bind.assert_called_once()
            runtime, = self.cache.glob("gs-*")
            self.assertEqual(run.call_args.args[0], [runtime / launcher.EXE, *args])
            self.assertEqual(run.call_args.kwargs["cwd"], runtime)
            with (self.cache / "launcher.lock").open("r+b") as lease:
                launcher.acquire(lease)
                with patch.object(launcher.time, "sleep"), self.assertRaises(OSError):
                    launcher.main(self.bundle, args)
            run.assert_called_once()
            self.assertEqual(launcher.main(self.bundle, args), 0)

    def test_kill_supervisor_ends_child(self):
        import ctypes as c
        from ctypes import wintypes as w

        kernel = c.WinDLL("kernel32", use_last_error=True)
        kernel.OpenProcess.restype = w.HANDLE
        kernel.WaitForSingleObject.argtypes = [w.HANDLE, w.DWORD]
        kernel.CloseHandle.argtypes = [w.HANDLE]
        code = """
import subprocess, sys
from scripts.windows_launcher import bind_lifetime
bind_lifetime()
child = subprocess.Popen([sys.executable, '-B', '-c', 'import time; time.sleep(8)'])
print(child.pid, flush=True)
child.wait()
"""
        with subprocess.Popen([sys.executable, "-B", "-c", code], stdout=subprocess.PIPE) as proc:
            child = kernel.OpenProcess(0x00100000, False, int(proc.stdout.readline()))
            self.assertTrue(child)
            try:
                self.assertEqual(kernel.WaitForSingleObject(child, 0), 258)
                proc.kill()
                proc.wait(timeout=3)
                self.assertEqual(kernel.WaitForSingleObject(child, 3000), 0)
            finally:
                kernel.CloseHandle(child)
