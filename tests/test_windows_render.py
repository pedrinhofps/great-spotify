"""Prova gráfica de distribuição Windows com fontes privadas."""
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest


@unittest.skipUnless(sys.platform == "win32", "Prova UCRT64 com Fontconfig privado")
class WindowsRender(unittest.TestCase):
    def test_all_frames(self):
        import cairo
        from scripts.windows_frames import run
        with TemporaryDirectory() as temp:
            out = Path(temp) / "Música de teste 音"
            self.assertEqual(run(out), 0, (out / "error.txt").read_text("utf8")
                             if (out / "error.txt").exists() else "")
            result = json.loads((out / "results.json").read_text("utf8"))
            expected = set("playing paused next previous volumeup volumedown mute like repeat shuffle playlist widekey".split())
            self.assertEqual(set(result["cumulative_ms"]), expected)
            self.assertGreaterEqual(result["svg"], 11)
            for name in expected:
                with (out / (name + ".png")).open("rb") as image:
                    frame = cairo.ImageSurface.create_from_png(image)
                    self.assertEqual(frame.get_width(), 452 if name == "widekey" else 196)
                    self.assertEqual(frame.get_height(), 196)
            self.assertNotEqual((out / "playing.png").read_bytes(), (out / "paused.png").read_bytes())
            with self.assertRaises(FileExistsError):
                run(out)
