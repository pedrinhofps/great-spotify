"""Roteamento real com mídia ausente e sessão de mixer sintética."""
import asyncio
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock

from great_spotify.runtime import ENCODER, load_manifest
from great_spotify.settings import ACTION_PREFIX
from great_spotify.windows_media import WindowsMedia
from great_spotify.windows_methods import VolumeMethods
from great_spotify.windows_runtime import WindowsRuntime
from great_spotify.windows_volume import WindowsVolume
from test_host_portable import DIAL, KEY, message
from test_windows_volume import Mixer


def config(left="none", right="none", press="none", release="none", revision=1):
    def route(action):
        return dict(action=action) if isinstance(action, str) else action
    return dict(schemaVersion=1, revision=revision, encoder=dict(
        version=1, left=route(left), right=route(right), press=route(press), release=route(release)))


def volume(direction, step=1, **extra):
    return dict(action="volume" + direction, volumeStep=step, volumeMethod="mixer", **extra)


class Encoders(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        root = TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.mixer = Mixer()
        self.methods = VolumeMethods(lambda: WindowsVolume(self.mixer, Path(root.name)))
        self.runtime = WindowsRuntime(WindowsMedia(None), load_manifest(), None, volume=self.methods)
        self.output = []
        self.connect()

    def connect(self):
        self.host = self.runtime.session(lambda packet: self.output.append(packet) or True)
        self.host.open("session")
        self.addCleanup(self.host.disconnect)

    def send(self, event, raw=None, context="a", device="dock", action=ENCODER, column=0):
        payload = dict(DIAL, coordinates=dict(column=column, row=0))
        if isinstance(event, int):
            payload["ticks"] = event
            event = "dialRotate"
        if raw is not None:
            payload["settings"] = raw
        self.host.receive(message(event, payload, context=context, device=device, action=action).encode())

    async def settle(self):
        for _ in range(12):
            await asyncio.sleep(0)

    async def test_default_offline_and_legacy(self):
        self.send("willAppear")
        self.assertEqual(self.host.routes.bindings["a"], dict(
            left=ACTION_PREFIX+"volumedown", right=ACTION_PREFIX+"volumeup", press=ACTION_PREFIX+"playpause"))
        self.assertEqual(self.host.options["a", "left"].options.step, 10)
        self.send(100)
        self.send("dialDown")
        self.send("dialUp")
        self.assertFalse(self.methods.active)
        self.send("willDisappear")
        self.send("willAppear", dict(schemaVersion=2, volumeStep=2, volumeMethod="mixer"),
                  action=ACTION_PREFIX+"volumeup")
        self.assertEqual(list(self.host.routes.bindings["a"]), ["right"])
        self.assertEqual(self.host.options["a", "right"].options.step, 2)
        self.assertEqual([x["event"] for x in self.output], ["registerPlugin"])

    async def test_original_action_reports_method_changes_only(self):
        action = ACTION_PREFIX + "mute"
        self.host.visual_inspectors["a"] = action
        self.send("willAppear", config(press="mute"), action=action)
        self.send("didReceiveSettings", config(press=volume("up"), revision=2), action=action)
        self.host._report_methods()
        self.assertEqual([p["payload"]["volumeAvailable"] for p in self.output[1:]],
                         [dict(internal=False, mixer=False), dict(internal=False, mixer=True)])
        self.send("propertyInspectorDidDisappear", action=action)
        self.assertFalse(self.host.method_status)

    async def test_every_action_and_none(self):
        self.host.controls.submit = Mock()
        self.host._toggle_like = Mock()
        self.host._start_playlist = Mock()
        self.send("willAppear", config())
        for n, action in enumerate(("next", "previous", "shuffle", "repeat", "playpause", "volumeup",
                                    "volumedown", "mute", "like", "playlist", "none", "widekey", "encoder"), 2):
            self.send("didReceiveSettings", config(press=action, revision=n))
            for event in ("dialUp", "dialDown", "dialDown", "dialUp", "dialUp"):
                self.send(event)
        self.assertEqual([c.args[0].split(".")[-1] for c in self.host.controls.submit.call_args_list],
                         ["next", "previous", "shuffle", "repeat", "playpause", "volumeup", "volumedown", "mute"])
        self.host._toggle_like.assert_called_once()
        self.host._start_playlist.assert_called_once()

    async def test_two_devices_revisions_and_removal(self):
        first = config(volume("down", 2, volumeLimit=10), volume("up", 5, volumeLimit=80),
                       dict(action="mute", volumeMethod="mixer"))
        second = config("previous", "next", "playpause")
        self.send("willAppear", first)
        self.send("willAppear", second, "b", "dock2")
        self.send(10)
        self.send(-3)
        self.send("dialDown")
        self.send("dialUp")
        self.send("didReceiveSettings", config(revision=2), "b", "dock2")
        self.send("didReceiveSettings", second, "b", "dock2")
        await self.settle()
        self.assertAlmostEqual(self.mixer.sample.level, .74)
        self.assertTrue(self.mixer.sample.muted)
        self.assertEqual(self.host.routes.bindings["b"], {})
        self.send(-100)
        self.send("willDisappear")
        await self.settle()
        self.assertAlmostEqual(self.mixer.sample.level, .74)
        self.assertFalse(self.methods.active)
        self.assertFalse(self.host.options)

    async def test_edges_reconnect_page_and_disconnection(self):
        submit = self.host.controls.submit = Mock()
        raw = config(press="previous", release="next")
        for event in ("willDisappear", "deviceDidDisconnect", "disconnect"):
            self.send("willAppear", raw)
            self.send("dialDown")
            if event == "disconnect":
                self.host.disconnect()
                self.connect()
            else:
                self.send(event)
            self.send("willAppear", raw)
            self.send("dialUp")
            self.send("willDisappear")
        self.assertEqual(submit.call_count, 3)
        self.send("willAppear", raw)
        self.send("dialDown")
        self.send("didReceiveSettings", config(press="previous", release="shuffle", revision=2))
        self.send("dialUp")
        self.assertEqual(submit.call_count, 4)

    async def test_signed_bursts_metrics_and_limits(self):
        self.send("willAppear", config(volume("down", 1), volume("up", 1)))
        self.send(-10)
        await self.settle()
        self.send("didReceiveSettings", config(volume("down"), volume("up", 2), revision=2))
        for _ in range(10):
            self.send(1)
        await self.settle()
        self.assertAlmostEqual(self.mixer.sample.level, .5)
        self.send("didReceiveSettings", config(volume("down"), volume("up"), revision=3))
        for n in (10, 50, 100, 256):
            self.send(-256)
            await self.settle()
            for _ in range(n):
                self.send(1)
            self.assertEqual(len(self.host.controls._pending), 1)
            await self.settle()
            self.assertAlmostEqual(self.mixer.sample.level, min(n, 100)/100)
        self.assertFalse(any(m["event"] == "setImage" for m in self.output))

    async def test_sensitive_rotation_and_cleanup(self):
        for _ in range(100):
            self.send("willAppear", config(left="like", right="widekey"))
            self.assertFalse(self.host.routes.bindings["a"])
            self.send("willDisappear")
        self.assertFalse(self.host.contexts or self.host.options or self.host.routes.bindings)
        self.send("willAppear", config(left=dict(action="like", allowRotation=True)))
        self.host.library = Mock(confirmed=True)
        self.host._like_source = lambda: ("on", ("test", "uri"))
        self.host._toggle_like = Mock()
        self.send(-50)
        self.send(-5)
        self.host._toggle_like.assert_called_once()

    async def test_incompatible_surface_and_future_schema(self):
        self.host.receive(message("willAppear", KEY, action=ENCODER).encode())
        self.assertFalse(self.host.contexts)
        self.send("willAppear", {"encoder": {"version": 3}})
        self.assertFalse(self.host.routes.bindings["a"])
        self.send(100)
        self.assertFalse(self.mixer.history)
