"""Contratos de sessão Windows executáveis sem COM."""
from dataclasses import replace
import unittest

from great_spotify.windows_audio_state import STORE, Target, select, spotify_image

KEY = Target("usb", "one", "music", 32, 456, "desktop", b"group")


class Identification(unittest.TestCase):
    def test_exact_roaming_path(self):
        self.assertEqual(spotify_image(r"C:\A\Spotify\SPOTIFY.EXE", "", r"C:\a"), "desktop")
        for path in ("Spotify.exe", r"C:\B\Spotify.exe", r"C:\A\Other\Spotify.exe",
                     r"C:\A\Spotify\Spotify.exe.bak"):
            self.assertIsNone(spotify_image(path, "", r"C:\A"))

    def test_package(self):
        self.assertEqual(spotify_image(r"D:\Apps\Spotify.exe", STORE, ""), "store")
        self.assertIsNone(spotify_image(r"D:\Apps\Spotify.exe", STORE + ".other", ""))
        self.assertIsNone(spotify_image(r"D:\Apps\Chrome.exe", STORE, ""))

    def test_same_group_does_not_imply_same_session(self):
        other = replace(KEY, instance="two")
        self.assertIsNone(select({KEY: 1, other: 1}))
        self.assertIsNone(select({KEY: 0, other: 0}))
        self.assertEqual(select({KEY: 1, other: 0}), KEY)

    def test_routing_and_expiration(self):
        bt = replace(KEY, output="bluetooth")
        self.assertIsNone(select({KEY: 1, bt: 1}))
        self.assertEqual(select({KEY: 2, bt: 0}), bt)
        self.assertIsNone(select({bt: 2}))
        self.assertIsNone(select({}))
