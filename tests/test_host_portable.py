"""Host local simulado. Nenhuma conexão a aplicativo ou dispositivo."""
import asyncio
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from great_spotify import encoders, protocol
from great_spotify.async_transport import Outbox, serve_host, taurilanzi
from great_spotify.render import VisualEngine
from great_spotify.runtime import HostSession, load_manifest
from great_spotify.scheduling import AsyncScheduler
from great_spotify.services import Unavailable
from great_spotify.settings import ACTION_PREFIX
from great_spotify.visual_assets import AssetStore

ACTION = ACTION_PREFIX + "next"
KEY = dict(controller="Keypad", coordinates=dict(column=1, row=0), width=196, height=196)
DIAL = dict(KEY, controller="Encoder")
INFO = dict(type=0, name="Ulanzi D200X", size=dict(columns=5, rows=3))


def message(event, payload=None, *, action=ACTION, context="one", device="dock"):
    return json.dumps(dict(event=event, payload=payload or {}, context=context,
                           device=device, action=action, deviceInfo=INFO))


class Dials(unittest.TestCase):
    def setUp(self):
        original = load_manifest()
        self.manifest = encoders.experimental_manifest(original)
        self.assertTrue(all(a["Controllers"] == ["Keypad"] for a in original["Actions"]))
        self.seen = []
        self.keys = []
        self.sent = []
        self.routes = encoders.Routes(self.manifest, lambda a, g: self.seen.append((a, g)))
        self.routes.bind("one", press=ACTION, release=ACTION_PREFIX + "previous",
                         left=ACTION_PREFIX + "volumedown", right=ACTION_PREFIX + "volumeup")
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.host = HostSession(self.manifest, lambda m: self.sent.append(m) or True,
                                on_press=lambda c, _: self.keys.append(c), on_dial=self.routes,
                                lcd_enabled=True, visual=VisualEngine(AssetStore(Path(tmp.name))))
        self.host.open("fake")
        self.addCleanup(self.host.disconnect)
        self.send("deviceDidConnect")
        self.send("willAppear", DIAL)

    def send(self, *args, **kw):
        self.host.receive(message(*args, **kw).encode())

    def test_catalog_preserves_experimental_id_only_for_existing_dials(self):
        actions = self.manifest["Actions"]
        self.assertEqual([a["UUID"] for a in actions if a.get("VisibleInActionsList", True)],
                         [a["UUID"] for a in load_manifest()["Actions"]])
        self.assertEqual(actions[-1]["UUID"], ACTION_PREFIX + "encoder")
        self.assertEqual(actions[-1]["Controllers"], ["Encoder"])

    def test_four_routes(self):
        self.assertEqual(len(self.routes.allowed), 10)
        with self.assertRaises(ValueError):
            self.routes.bind("one", press=ACTION_PREFIX + "widekey")
        for event in ("dialDown", "dialDown", "keyDown", "keyUp"):
            self.send(event, DIAL)
        for steps in (-3, 2):
            self.send("dialRotate", dict(DIAL, ticks=steps, pressed=False))
        self.send("dialUp", DIAL)
        self.send("dialUp", DIAL)
        self.assertEqual([(a.removeprefix(ACTION_PREFIX), g.direction, g.steps, g.pressed)
                          for a, g in self.seen],
                         [("next", "press", 1, True), ("volumedown", "left", 3, True),
                          ("volumeup", "right", 2, True), ("previous", "release", 1, False)])
        self.assertEqual(self.keys, [])
        self.assertEqual([m["event"] for m in self.sent], ["registerPlugin"])

    def test_burst_and_legacy(self):
        for _ in range(100):
            self.send("dialRotate", dict(DIAL, ticks=-1))
        self.assertEqual(sum(g.steps for _, g in self.seen), 100)
        self.send("willDisappear")
        self.send("willAppear", KEY)
        self.send("dialDown", DIAL)
        self.send("keyDown", KEY)
        self.send("keyDown", KEY)
        self.send("keyUp", KEY)
        self.assertEqual(self.keys, ["one"])
        self.assertEqual(len(self.seen), 100)
        self.assertEqual(self.sent[-1]["event"], "setImage")

    def test_invalid_and_stale(self):
        for ticks in (True, "1", 0, 257, -257, None, 1.2):
            self.assertIsNone(protocol.decode(message("dialRotate", dict(DIAL, ticks=ticks)).encode()))
        for col in (-1, 0, 2, 3, True):
            self.send("dialDown", dict(DIAL, coordinates=dict(column=col, row=0)))
        for wrong in (dict(device="other"), dict(context="old"), dict(action=ACTION_PREFIX + "mute")):
            self.send("dialDown", DIAL, **wrong)
        self.send("deviceDidDisconnect")
        self.send("dialDown", DIAL)
        self.assertEqual(self.seen, [])

    def test_settings_for_encoder(self):
        for revision in (3, 2):
            self.send("didReceiveSettings", {"settings": {"schemaVersion": 1, "revision": revision}})
        self.assertEqual(self.host.contexts["one"].settings.revision, 3)
        self.assertEqual(len(self.sent), 1)

    def test_codec_injection(self):
        class Codec:
            @staticmethod
            def register_message(uuid):
                return {"registration": uuid}
        emitted = []
        session = HostSession(load_manifest(), lambda m: emitted.append(m) or True, codec=Codec)
        session.open("local")
        self.assertEqual(emitted, [{"registration": "local"}])
        session.disconnect()


class WebSocket(unittest.IsolatedAsyncioTestCase):
    async def test_backpressure(self):
        for invalid in ({"bad": float("nan")}, {"x": "x" * protocol.MAX_PACKET_BYTES}):
            self.assertFalse(Outbox().send(invalid))
        out = Outbox()
        for _ in range(32):
            self.assertTrue(out.send({}))
        self.assertFalse(out.send({}))
        self.assertTrue(out.failed.is_set())
        with self.assertRaises(ValueError):
            await taurilanzi(["-port", "0"], None)

    async def test_loopback(self):
        from websockets.asyncio.server import serve
        history = []
        received = []
        with TemporaryDirectory() as tmp:
            def factory(send):
                host = HostSession(load_manifest(), send, scheduler=AsyncScheduler(), lcd_enabled=True,
                                   visual=VisualEngine(AssetStore(Path(tmp))))
                history.append(host)
                return host

            async def simulated(ws):
                received.append(json.loads(await ws.recv()))
                if len(history) == 1:
                    await ws.send(message("deviceDidConnect"))
                    await ws.send(message("willAppear", KEY))
                    received.append(json.loads(await ws.recv()))
                    await ws.send(message("didReceiveSettings", {"settings": {"schemaVersion": 1, "revision": 7}}))
                    await ws.send(message("propertyInspectorDidAppear"))
                    await ws.send(message("sendToPlugin", {"command": "visual-preview", "request": 1,
                                                           "visual": {"schemaVersion": 1}}))
                    received.append(json.loads(await ws.recv()))
                    received.append(history[0].contexts["one"].settings.revision)
                    await ws.close(code=1011)
                else:
                    received.append(dict(history[-1].contexts))
                    await ws.close()

            async with serve(simulated, "127.0.0.1", 0) as server:
                args = ["-port", str(server.sockets[0].getsockname()[1]), "-pluginUUID", "fake",
                        "-registerEvent", "registerPlugin", "-info", "{}"]
                await asyncio.wait_for(taurilanzi(args, factory), 10)
            register = {"event": "registerPlugin", "uuid": "fake"}
            self.assertEqual(received[0], register)
            self.assertEqual(received[1]["event"], "setImage")
            self.assertTrue(received[1]["payload"]["image"].startswith("data:image/png;base64,"))
            self.assertEqual(received[2]["event"], "sendToPropertyInspector")
            self.assertEqual(received[2]["context"], "one")
            self.assertEqual(received[3:], [7, register, {}])
            self.assertTrue(all(not h.connected and not h.contexts and not h.scheduler.handles for h in history))

    async def test_cancel(self):
        from websockets.asyncio.server import serve
        ready = asyncio.Event()
        sessions = []

        async def waiting(ws):
            await ws.recv()
            ready.set()
            await ws.wait_closed()

        def factory(send):
            host = HostSession(load_manifest(), send, scheduler=AsyncScheduler())
            sessions.append(host)
            return host

        async with serve(waiting, "127.0.0.1", 0) as server:
            task = asyncio.create_task(serve_host(server.sockets[0].getsockname()[1], "fake", factory))
            try:
                await asyncio.wait_for(ready.wait(), 5)
            finally:
                task.cancel()
                with self.assertRaises(asyncio.CancelledError):
                    await task
        self.assertEqual(len(sessions), 1)
        self.assertFalse(sessions[0].connected)
        self.assertFalse(sessions[0].send({}))

    async def test_retry_limit(self):
        from websockets.asyncio.server import serve
        calls = []

        async def broken(ws):
            calls.append(await ws.recv())
            await ws.close(code=1011)

        async with serve(broken, "127.0.0.1", 0) as server:
            with self.assertRaises(Unavailable):
                await serve_host(server.sockets[0].getsockname()[1], "fake",
                                 lambda send: HostSession(load_manifest(), send), retries=1, delay=0)
        self.assertEqual(len(calls), 2)
