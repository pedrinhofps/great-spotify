"""Servidor Connect em loopback sem tokens, login ou aplicativos reais."""
import asyncio
from dataclasses import replace
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import time
from types import SimpleNamespace
import unittest
from urllib.parse import parse_qs, urlsplit

from great_spotify.controls import PlaybackControls
from great_spotify.mpris_state import MediaState, Track, Playback, SPOTIFY
from great_spotify.scheduling import AsyncScheduler
from great_spotify.services import CommandResult as R
from great_spotify.settings import ACTION_PREFIX, read_settings
from great_spotify.spotify_api import SpotifyApi
from great_spotify.spotify_models import HttpResult
from great_spotify.windows_connect import ConnectVolume, LocalBinding, PLAY
from great_spotify.windows_methods import VolumeMethods

URI = "spotify:track:" + "a" * 22


class Server:
    def __init__(self):
        self.device = dict(id="local", name="PC", type="Computer", is_active=True,
                           is_private_session=False, is_restricted=False, supports_volume=True,
                           volume_percent=40)
        self.player = dict(item=dict(uri=URI), is_playing=True, progress_ms=5000)
        self.extra = []
        self.tasks = set()
        self.requests = []
        self.writes = []
        self.errors = []
        self.pause = None
        self.ignore = False

    async def serve(self, reader, writer):
        try:
            header = await reader.readuntil(b"\r\n\r\n")
            verb, path, _ = header.decode().splitlines()[0].split()
            self.requests.append((verb, path))
            status, body = 200, {}
            if self.errors:
                status = self.errors.pop(0)
            elif path == "/v1/me/player/devices":
                body = dict(devices=[self.device, *self.extra])
            elif path == "/v1/me/player":
                body = dict(device=self.device, **self.player)
            elif verb == "PUT" and path.startswith("/v1/me/player/volume?"):
                query = parse_qs(urlsplit(path).query)
                assert query["device_id"] == ["local"] and len(query) == 2
                value = int(query["volume_percent"][0])
                assert 0 <= value <= 100
                self.writes.append((time.perf_counter(), value))
                if not self.ignore:
                    self.device["volume_percent"] = value
                status = 204
            else:
                raise AssertionError(path)
            if self.pause:
                event, self.pause = self.pause, None
                await event.wait()
            writer.write(f"HTTP/1.1 {status} Test\r\nContent-Type: application/json\r\nRetry-After: 20\r\nConnection: close\r\n\r\n".encode()
                         + (json.dumps(body).encode() if status != 204 else b""))
            await writer.drain()
        finally:
            writer.close()

    def request(self, method, url, callback, **kwargs):
        assert url.startswith("https://api.spotify.com/v1/me/player")
        assert kwargs["body"] is None

        async def send():
            reader, writer = await asyncio.open_connection("127.0.0.1", self.port)
            path = url.removeprefix("https://api.spotify.com")
            writer.write(f"{method} {path} HTTP/1.1\r\nHost: localhost\r\n\r\n".encode())
            try:
                header, data = (await reader.read()).split(b"\r\n\r\n")
                status = int(header.split()[1])
                error = {401: "unauthorized", 403: "forbidden", 404: "not_found", 429: "rate_limited",
                         504: "timeout", 503: "network"}.get(status, "")
                callback(HttpResult(json.loads(data) if data else None, error,
                                    20 if status == 429 else None, status=status))
            finally:
                writer.close()
        task = asyncio.create_task(send())
        self.tasks.add(task)
        task.add_done_callback(self.tasks.discard)


class Session:
    generation = 1
    tokens = SimpleNamespace(scopes=PLAY)
    renewals = 0

    def access(self, scopes, ready, rejected=None):
        if rejected:
            self.renewals += 1
        ready("fixture", "")

    def mark_rejected(self, token):
        pass

    def reject(self, token):
        pass


class Connect(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.server = Server()
        self.http = await asyncio.start_server(self.server.serve, "127.0.0.1", 0)
        self.server.port = self.http.sockets[0].getsockname()[1]
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.scheduler = AsyncScheduler()
        self.api = SpotifyApi(Session(), self.server, scheduler=self.scheduler)
        track = Track(title="Exemplo")
        self.media = SimpleNamespace(target_generation=1, available=True,
            state=MediaState(player=SPOTIFY, playback=Playback.PLAYING, track=track),
            subscribe=lambda notify: lambda: None, owner_for=lambda state: "gsm", position_us=lambda: 5000000)
        self.binding = LocalBinding("conta", 1, "gsm", 1, ("local", "PC", "Computer"), URI, track)
        self.methods = VolumeMethods(lambda: self.fail("Mixer não solicitado"), self.factory)
        self.queue = PlaybackControls(self.media, None, volume=self.methods)
        self.queue.open()
        await self.start()
        self.server.requests.clear()

    def factory(self):
        self.volume = ConnectVolume(self.api, self.media, lambda: self.binding, self.root)
        return self.volume

    async def start(self):
        self.methods.select(set())
        self.methods.select({"internal"})
        for _ in range(200):
            if self.volume.available:
                return
            await asyncio.sleep(.01)
        self.fail("Sem descoberta")

    async def asyncTearDown(self):
        self.queue.close()
        self.methods.close()
        self.api.close()
        self.http.close()
        await self.http.wait_closed()
        if self.server.tasks:
            await asyncio.gather(*self.server.tasks)
        await asyncio.sleep(.01)
        self.scheduler.close()

    def press(self, kind="volumeup", step=1, current=lambda: True, **extra):
        action = ACTION_PREFIX + kind
        settings = read_settings(dict(schemaVersion=2, volumeStep=step, **extra), action)
        future = asyncio.get_running_loop().create_future()
        self.queue.submit(action, settings, future.set_result, current=current)
        return future

    async def test_bursts(self):
        self.server.device["volume_percent"] = 0
        await self.start()
        for n in (1, 3, 10, 50, 100):
            for kind, expected in (("volumeup", n), ("volumedown", 0)):
                self.server.requests.clear()
                self.server.writes.clear()
                results = await asyncio.gather(*(self.press(kind) for _ in range(n)))
                self.assertEqual(results, [R.CONFIRMED]*n)
                self.assertEqual(self.volume.percent, expected)
                self.assertEqual(len(self.server.writes), 1)
                self.assertEqual(len(self.server.requests), 5)

    async def test_reverse_limit_mute_order(self):
        results = await asyncio.gather(self.press(step=8, volumeLimit=42), self.press("volumedown", 5),
            self.press(step=7), self.press("mute"), self.press("mute"), self.press("volumedown", 100, volumeLimit=10))
        self.assertEqual(results, [R.CONFIRMED]*6)
        self.assertEqual([v for _, v in self.server.writes], [44, 0, 44, 10])

    async def test_memory_restart_switch_account(self):
        await self.press("mute")
        await self.start()
        self.assertEqual(await self.press("mute"), R.CONFIRMED)
        self.assertEqual(self.volume.percent, 40)
        await self.press("mute")
        self.binding = replace(self.binding, account="outra")
        await self.start()
        self.assertEqual(await self.press("mute"), R.NO_MEMORY)
        await self.press("mute", restoreMode="fixed", restoreVolume=12)
        self.assertEqual(self.volume.percent, 12)

    async def test_remote_private_ambiguous_and_restricted(self):
        original = self.server.device.copy()
        for update in (dict(type="TV"), dict(type="Smartphone"), dict(id="outro"),
                       dict(name="Outro"), dict(is_restricted=True), dict(is_private_session=True),
                       dict(is_active=False), dict(supports_volume=False), dict(volume_percent=True)):
            self.server.device.update(update)
            self.assertEqual(await self.press(), R.STALE)
            self.server.device = original.copy()
            await self.start()
        self.server.extra = [dict(original, id="outra")]
        self.assertEqual(await self.press(), R.STALE)
        self.assertFalse(self.server.writes)

    async def test_no_binding_no_fallback(self):
        self.binding = None
        self.assertEqual(await self.press(), R.UNAVAILABLE)
        self.assertFalse(self.server.requests)

    async def test_external_during_burst(self):
        pending = [self.press() for _ in range(10)]
        self.server.device["volume_percent"] = 65
        self.assertEqual(await asyncio.gather(*pending), [R.STALE]*10)
        self.assertEqual(self.volume.percent, 65)
        self.assertFalse(self.server.writes)

    async def test_change_during_request(self):
        for change in ("method", "device", "generation", "track"):
            gate = self.server.pause = asyncio.Event()
            valid = True
            result = self.press(current=lambda: valid)
            async with asyncio.timeout(2):
                while self.server.pause:
                    await asyncio.sleep(.005)
            if change == "method":
                valid = False
            elif change == "device":
                self.server.device["id"] = "tv"
            elif change == "generation":
                self.media.target_generation += 1
            else:
                self.server.player["item"] = dict(uri=URI[:-1]+"x")
            gate.set()
            self.assertNotEqual(await result, R.CONFIRMED)
            self.media.target_generation = 1
            self.server.device["id"] = "local"
            self.server.player["item"] = dict(uri=URI)
            await self.start()
        self.assertFalse(self.server.writes)

    async def test_pending_not_confirmed_and_bounded(self):
        self.server.ignore = True
        self.assertEqual(await self.press(), R.UNCONFIRMED)
        self.assertEqual(self.volume.percent, 40)
        self.assertIsNone(self.volume.desired)
        self.assertEqual(len(self.server.writes), 1)

    async def test_unauthorized_renewal_once(self):
        self.server.errors = [401]
        self.assertEqual(await self.press(), R.CONFIRMED)
        self.assertEqual(self.api.session.renewals, 1)

    async def test_errors_and_backoff(self):
        for status, expected in ((403, R.DENIED), (404, R.UNAVAILABLE), (429, R.BUSY)):
            if status != 403:
                await self.start()
            self.server.errors = [status]
            self.assertEqual(await self.press(), expected)
        self.assertGreater(self.api.limited_until, time.monotonic())
        self.assertEqual(await self.press(), R.UNAVAILABLE)
        self.assertFalse(self.server.writes)

    async def test_timeout_and_network(self):
        self.server.errors = [504, 503]
        self.assertEqual(await self.press(), R.CONFIRMED)
        self.assertEqual(len(self.server.requests), 7)
        self.assertEqual(len(self.server.writes), 1)

    async def test_pending_while_polling(self):
        gate = self.server.pause = asyncio.Event()
        self.volume._schedule(0)
        await asyncio.sleep(.03)
        result = self.press()
        await asyncio.sleep(.06)
        gate.set()
        self.assertEqual(await asyncio.wait_for(result, 2), R.CONFIRMED)
        self.assertEqual(self.volume.percent, 41)

    async def test_alternating_steps_and_no_net_change(self):
        results = await asyncio.gather(*(self.press(k) for _ in range(50)
                                         for k in ("volumeup", "volumedown")))
        self.assertEqual(results, [R.AT_LIMIT]*100)
        self.assertEqual(self.volume.percent, 40)
        self.assertFalse(self.server.writes)

    async def test_rapid_dial_ticks_during_first_request(self):
        gate = self.server.pause = asyncio.Event()
        results = [self.press()]
        async with asyncio.timeout(2):
            while self.server.pause:
                await asyncio.sleep(.005)
        results.extend(self.press() for _ in range(49))
        results.extend(self.press("volumedown") for _ in range(10))
        gate.set()
        self.assertEqual(await asyncio.gather(*results), [R.CONFIRMED]*60)
        self.assertEqual([v for _, v in self.server.writes], [41, 80])

    async def test_dial_extends_only_before_put(self):
        action = ACTION_PREFIX + "volumeup"
        settings = read_settings(dict(schemaVersion=2, volumeStep=2), action)

        def rotate(n):
            result = asyncio.get_running_loop().create_future()
            self.queue.submit(action, settings, result.set_result, ticks=n)
            return result

        gate = self.server.pause = asyncio.Event()
        first = rotate(1)
        async with asyncio.timeout(2):
            while self.server.pause:
                await asyncio.sleep(.005)
        during_read = rotate(9)
        gate.set()
        self.assertEqual(await asyncio.gather(first, during_read), [R.CONFIRMED]*2)
        self.assertEqual([level for _, level in self.server.writes], [60])
        original = self.volume._read
        confirming = asyncio.Event()
        resume = asyncio.Event()

        async def delay_confirmation(*args):
            if self.volume.desired is not None:
                confirming.set()
                await resume.wait()
            return await original(*args)

        self.volume._read = delay_confirmation
        second = rotate(2)
        await asyncio.wait_for(confirming.wait(), 2)
        pending = rotate(3)
        resume.set()
        self.assertEqual(await asyncio.gather(second, pending), [R.CONFIRMED]*2)
        self.assertEqual([level for _, level in self.server.writes], [60, 64, 70])

    async def test_close_during_read(self):
        gate = self.server.pause = asyncio.Event()
        result = self.press()
        async with asyncio.timeout(2):
            while self.server.pause:
                await asyncio.sleep(.005)
        self.methods.select(set())
        gate.set()
        self.assertEqual(await asyncio.wait_for(result, 2), R.CANCELLED)
        self.assertFalse(self.server.writes)

    async def test_explicit_method_only_and_reselection(self):
        from great_spotify.windows_volume import WindowsVolume
        from test_windows_volume import Mixer
        native = Mixer()
        self.methods.factories["mixer"] = lambda: WindowsVolume(native, self.root)
        self.methods.select({"internal", "mixer"})
        self.assertEqual(await self.press(volumeMethod="mixer", step=8), R.CONFIRMED)
        self.assertAlmostEqual(native.sample.level, .48)
        self.assertFalse(self.server.requests)
        self.assertEqual(await self.press("mute"), R.CONFIRMED)
        self.assertEqual(self.volume.percent, 0)
        self.assertFalse(native.sample.muted)
        self.assertEqual(self.methods.provider("mixer").state.volume, native.sample.level)
        self.assertEqual(self.methods.provider("internal").state.volume, 0)
        self.assertEqual(await self.press("mute", volumeMethod="mixer"), R.CONFIRMED)
        self.assertTrue(native.sample.muted)
        self.assertEqual(await self.press("mute"), R.CONFIRMED)
        self.assertEqual(self.volume.percent, 40)
        self.assertTrue(native.sample.muted)
        self.assertAlmostEqual(native.sample.level, .48)
        old = self.press(volumeMethod="mixer")
        self.methods.select({"internal"})
        self.methods.select({"internal", "mixer"})
        self.assertEqual(await old, R.CANCELLED)
        self.assertAlmostEqual(native.sample.level, .48)

    async def test_mixer_unavailable_by_default_at_runtime(self):
        from great_spotify.windows_runtime import WindowsRuntime
        from great_spotify.windows_media import WindowsMedia
        from great_spotify.runtime import load_manifest
        from great_spotify.windows_volume import WindowsVolume
        from test_host_portable import KEY, message
        from test_windows_volume import Mixer
        native = Mixer()
        methods = VolumeMethods(lambda: WindowsVolume(native, self.root))
        host = WindowsRuntime(WindowsMedia(None), load_manifest(), None, volume=methods).session(lambda _: True)
        self.addCleanup(host.disconnect)
        host.open("fake")
        action = ACTION_PREFIX + "volumeup"

        def send(event, **settings):
            host.receive(message(event, dict(KEY, settings=settings), action=action).encode())

        send("willAppear")
        send("keyDown")
        self.assertFalse(methods.active)
        self.assertFalse(native.history)
        send("keyUp")
        raw = dict(schemaVersion=2, revision=2, volumeMethod="mixer", volumeStep=5)
        send("didReceiveSettings", **raw)
        self.assertEqual(set(methods.active), {"mixer"})
        send("keyDown", **raw)
        await asyncio.sleep(.01)
        self.assertAlmostEqual(native.sample.level, .45)
        send("willDisappear")
        self.assertFalse(methods.active)
