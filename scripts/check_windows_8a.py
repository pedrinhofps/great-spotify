"""Fotografia da 1.0.1. Testes sintéticos sem WinRT, host ou sessão real."""
import asyncio
import json
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

HERE = Path(__file__).resolve().parent
PLUGIN = HERE.parent / "plugin" / "io.github.pedrinhofps.greatspotify.sdPlugin"
sys.path[:0] = [str(HERE), str(PLUGIN)]
from probe_media_windows import category, observe
from great_spotify import lcd, protocol
from great_spotify.__main__ import host_options


class Contract(unittest.TestCase):
    def test_argv(self):
        args = host_options(["-port", "12345", "-pluginUUID", "fake",
                             "-registerEvent", "registerPlugin", "-info", "{}"])
        self.assertEqual(protocol.register_message(args.pluginUUID),
                         {"event": "registerPlugin", "uuid": "fake"})
        self.assertIsNone(host_options(["127.0.0.1", "3906", "en"]))

    def test_dial_gap_101(self):
        # Documenta o limite da base. Trocar a expectativa ao implementar a 8G.
        manifest = json.loads((PLUGIN / "manifest.json").read_bytes())
        self.assertEqual(len(manifest["Actions"]), 11)
        self.assertTrue(all(action["Controllers"] == ["Keypad"] for action in manifest["Actions"]))
        for event in ("keyDown", "keyUp", "dialDown", "dialUp", "dialRotate"):
            raw = json.dumps({"event": event, "context": "fake", "payload": {"ticks": 1}})
            self.assertEqual(protocol.decode(raw.encode()) is None, event.startswith("dial"))

    def test_lcd(self):
        self.assertTrue(lcd.compatible_grid({"type": 0, "size": {"rows": 3, "columns": 5}}))
        for x, y, width, kind, valid in [(1, 0, 196, "Keypad", True), (0, 0, 196, "Keypad", False),
                                          (3, 2, 452, "Keypad", True), (1, 0, 196, "Encoder", False),
                                          (3, 2, 452, "Encoder", False)]:
            payload = {"width": width, "height": 196, "controller": kind,
                       "coordinates": {"column": x, "row": y}}
            packet = protocol.Packet("willAppear", "c", None, payload, "d")
            placement = lcd.WidePlacement if width == 452 else lcd.SquarePlacement
            self.assertEqual(bool(placement.read(packet)), valid)

    def test_players(self):
        self.assertEqual(category("SpotifyAB.SpotifyMusic_zpdnekdrzrea0!Spotify"), "spotify")
        self.assertEqual(category("Spotify.exe"), "spotify")
        self.assertNotEqual(category("FakeSpotify"), "spotify")
        self.assertEqual(category("firefox.exe"), "browser")
        self.assertEqual(category("unidentified"), "other")


class Media(unittest.IsolatedAsyncioTestCase):
    async def test_reconnect_and_redaction(self):
        manager = Mock()
        old, new = Mock(), Mock()
        browser = SimpleNamespace(source_app_user_model_id="chrome.exe")
        manager.get_sessions.return_value = [old, browser]
        loop = asyncio.get_running_loop()

        async def properties():
            return SimpleNamespace(artist="private", title="private", album_title="private", thumbnail=None)

        for app in (old, new):
            app.source_app_user_model_id = "Spotify.exe"
            app.try_get_media_properties_async = properties
            app.get_timeline_properties.return_value = SimpleNamespace(
                end_time=100, start_time=0, position=15, max_seek_time=90, min_seek_time=0)
            app.get_playback_info.return_value = SimpleNamespace(
                playback_status=1, is_shuffle_active=False, auto_repeat_mode=0,
                controls=Mock(**{"is_" + k + "_enabled": True for k in
                                 "play pause play_pause_toggle next previous playback_position shuffle repeat".split()}))

        def replace():
            manager.get_sessions.return_value = [new]
            manager.add_sessions_changed.call_args.args[0]()

        loop.call_soon(replace)
        report = await observe(manager, .25)
        self.assertEqual(len(report["samples"]), 2)
        for sample in report["samples"]:
            self.assertTrue(sample["spotify"][0]["title"])
        for app in (old, new):
            app.remove_media_properties_changed.assert_called_once()
        self.assertNotIn("private", json.dumps(report))


if __name__ == "__main__":
    unittest.main()
