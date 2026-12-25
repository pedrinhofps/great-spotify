"""OAuth PKCE e DPAPI em perfis descartáveis."""
import asyncio
from pathlib import Path
import socket
import subprocess
from unittest.mock import patch
import sys
from tempfile import TemporaryDirectory
import unittest
from urllib.parse import parse_qs, urlsplit

if sys.platform != "win32":
    raise unittest.SkipTest("DPAPI do Windows")

from great_spotify.windows_oauth import Authorization
from great_spotify.windows_vault import WindowsStore
from great_spotify.spotify_oauth import challenge
from great_spotify.spotify_credentials import SCOPES
from great_spotify.scheduling import AsyncScheduler
from great_spotify.spotify_session import SpotifySession
from great_spotify.spotify_models import HttpResult


class Auth(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "Conexão 音"
        self.results = []
        self.urls = []
        self.calls = []
        self.now = 100
        self.revoked = False

    async def until(self, check):
        async with asyncio.timeout(4):
            while not check():
                await asyncio.sleep(.005)

    def auth(self, *args, **kwargs):
        self.attempt = Authorization(*args, browser=self.urls.append, **kwargs)
        return self.attempt

    async def visit(self, query, *, host="127.0.0.1", path="/callback"):
        port = self.attempt.port
        reader, writer = await asyncio.open_connection("127.0.0.1", port)
        writer.write(f"GET {path}?{query} HTTP/1.1\r\nHost: {host}:{port}\r\n\r\n".encode())
        response = await reader.read()
        writer.close()
        await writer.wait_closed()
        return response

    async def test_callback(self):
        self.auth("a"*32, SCOPES, lambda *args: self.results.append(args)).start()
        await self.until(lambda: self.urls)
        query = parse_qs(urlsplit(self.urls[0]).query)
        self.assertEqual(query["code_challenge_method"], ["S256"])
        self.assertEqual(set(query["scope"][0].split()), SCOPES)
        self.assertIn(b"400 Bad", await self.visit("code=wrong&state=wrong"))
        valid = "code=synthetic&state=" + self.attempt.state
        self.assertIn(b"400 Bad", await self.visit(valid, host="localhost"))
        self.assertIn(b"400 Bad", await self.visit(valid, path="/callback/"))
        self.assertIn(b"400 Bad", await self.visit(valid + "&code=duplicate"))
        self.assertFalse(self.results)
        response = await self.visit(valid)
        self.assertIn(b"200 OK", response)
        self.attempt.cancel()
        self.attempt.start()
        await asyncio.sleep(0)
        self.assertEqual(len(self.urls), 1)
        self.assertNotIn(b"synthetic", response)
        self.assertEqual(len(self.results), 1)
        self.assertEqual(query["code_challenge"], [challenge(self.results[0][2])])
        self.assertFalse(self.attempt.server.is_serving())

    async def test_expiry_cancel_denied(self):
        for reason in ("expired", "cancelled", "denied"):
            self.urls.clear()
            self.auth("a"*32, SCOPES, lambda *args: self.results.append(args[0]),
                      timeout=.05 if reason == "expired" else 2).start()
            await self.until(lambda: self.urls)
            if reason == "cancelled":
                self.attempt.cancel()
            if reason == "denied":
                await self.visit("error=access_denied&state=" + self.attempt.state)
            await self.until(lambda: reason in self.results)
            self.assertFalse(self.attempt.server.is_serving())

    async def test_close_with_finished_job_before_discard_callback(self):
        store = WindowsStore(self.root)
        done = asyncio.get_running_loop().create_future()
        done.set_result(None)
        store.tasks.add(done)
        await store.aclose()
        self.assertFalse(store.tasks)

    async def test_native_lock_integrity_processes(self):
        store = WindowsStore(self.root)
        store.acquire()
        self.addAsyncCleanup(store.aclose)
        store._perform("store", "synthetic-only"*800)
        data = store.secret.read_bytes()
        self.assertNotIn(b"synthetic-only", data)
        script = """from great_spotify.windows_vault import WindowsStore
from pathlib import Path
import sys,asyncio
store=WindowsStore(Path(sys.argv[1]))
try:
    store.acquire()
except OSError:
    sys.exit(3)
assert store._perform("lookup")=="synthetic-only"*800
store._perform("clear")
asyncio.run(store.aclose())
"""
        async def child():
            return (await asyncio.to_thread(subprocess.run, [sys.executable, "-c", script, self.root],
                                            timeout=10)).returncode
        self.assertEqual(await child(), 3)
        store.secret.write_bytes(data[:50])
        with self.assertRaises((OSError, ValueError)):
            store._perform("lookup")
        self.assertTrue(store.secret.exists())
        store.secret.write_bytes(data)
        await store.aclose()
        self.assertEqual(await child(), 0)
        self.assertFalse(store.secret.exists())

    def request(self, method, url, done, **kw):
        self.calls.append(method)
        if method == "POST":
            form = parse_qs(kw["body"].decode())
            if "code" in form:
                query = parse_qs(urlsplit(self.urls[-1]).query)
                self.assertEqual(form["redirect_uri"], query["redirect_uri"])
                self.assertEqual(challenge(form["code_verifier"][0]), query["code_challenge"][0])
        if url.endswith("/me"):
            result = HttpResult(data=dict(type="user", account_id="example"))
        elif self.revoked:
            result = HttpResult(error="invalid_grant")
        else:
            result = HttpResult(data=dict(access_token="fixtureA", refresh_token="fixtureB",
                token_type="Bearer", scope=" ".join(SCOPES), expires_in=120))
        asyncio.get_running_loop().call_soon(done, result)

    async def session(self):
        store = WindowsStore(self.root)
        scheduler = AsyncScheduler()
        session = SpotifySession(self, store, store, self.auth, clock=lambda: self.now, scheduler=scheduler)
        self.addAsyncCleanup(store.aclose)
        self.addCleanup(scheduler.close)
        self.addCleanup(session.close)
        session.initialize()
        await self.until(lambda: not session.busy)
        return session

    async def test_restore_refresh_revoke(self):
        session = await self.session()
        session.connect("a"*32, SCOPES)
        await self.until(lambda: self.urls)
        await self.visit("code=synthetic&state=" + self.attempt.state)
        await self.until(lambda: session.saved)
        self.assertNotIn("fixture", str(session.status()))
        session.close()
        await session.file.aclose()
        session = await self.session()
        self.assertTrue(session.saved)
        self.now += 121
        for _ in range(10):
            session.access(SCOPES, lambda v, err: self.results.append(err))
        await self.until(lambda: len(self.results) == 10)
        self.assertEqual(self.results, [""]*10)
        self.assertEqual(self.calls, ["POST", "GET", "POST"])
        self.now += 121
        self.revoked = True
        session.access(SCOPES, lambda *a: None)
        await self.until(lambda: session.state == "unauthorized")
        self.assertFalse(session.file.secret.exists())

    async def test_shared_listener_retry_and_release(self):
        session = await self.session()
        for _ in range(8):
            session.connect("a"*32, SCOPES)
        await self.until(lambda: self.urls)
        self.assertEqual(len(self.urls), 1)
        old = self.attempt
        old.start()
        session.connect("b"*32, SCOPES)
        self.assertIs(session.pending, old)
        self.assertTrue(session.status()["authorizing"])
        self.assertEqual(session.status()["redirectUri"], "http://127.0.0.1:8765/callback")
        self.assertEqual(old.server.sockets[0].getsockname(), ("127.0.0.1", old.port))
        self.assertGreater(old.port, 0)
        self.assertEqual(old.redirect_uri, f"http://127.0.0.1:{old.port}/callback")
        reader, writer = await asyncio.open_connection("127.0.0.1", old.port)
        await self.until(lambda: old.clients)
        stale = old.state
        session.cancel()
        await self.until(lambda: not old.clients)
        writer.close()
        await writer.wait_closed()
        self.assertFalse(old.server.sockets)
        self.assertEqual(session.state, "cancelled")
        session.connect("a"*32, SCOPES)
        await self.until(lambda: len(self.urls) == 2)
        self.assertIn(b"400 Bad", await self.visit("code=synthetic&state=" + stale))
        self.assertFalse(self.calls)
        await self.visit("code=synthetic&state=" + self.attempt.state)
        await self.until(lambda: session.saved)
        self.assertEqual(self.calls, ["POST", "GET"])
        self.assertFalse(self.attempt.server.sockets)

    async def test_winsock_classification_and_retry(self):
        session = await self.session()
        for number, state in ((10013, "loopback_denied"), (10048, "loopback_busy"), (10055, "listener_failed")):
            with patch.object(socket.socket, "bind", side_effect=OSError(number, "fixture")):
                session.connect("a"*32, SCOPES)
                await self.until(lambda: not session.busy and session.pending is None)
            self.assertEqual(session.state, state)
            self.assertFalse(session.status()["authorizing"])
        session.connect("a"*32, SCOPES)
        await self.until(lambda: self.urls)
        session.cancel()

    async def test_browser_failure_and_immediate_cancel(self):
        def fail(_):
            raise OSError()
        attempt = Authorization("a"*32, SCOPES, lambda *args: self.results.append(args[0]), browser=fail)
        attempt.start()
        await self.until(lambda: self.results)
        self.assertEqual(self.results, ["browser_failed"])
        self.assertFalse(attempt.server.sockets)
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", attempt.port))
        self.auth("a"*32, SCOPES, lambda *args: self.results.append(args[0])).start()
        self.attempt.cancel()
        await asyncio.sleep(0)
        self.assertFalse(self.urls)
        self.assertEqual(self.results[-1], "cancelled")

    async def test_inspectors_share_status_and_cancel(self):
        from great_spotify.runtime import HostSession, load_manifest, LIKE, PLAYLIST
        session = await self.session()
        packets = []
        host = HostSession(load_manifest(), lambda p: packets.append(p) or True,
                           spotify=session, scheduler=session.scheduler)
        host.open("test")
        self.addCleanup(host.disconnect)
        host.visual_inspectors.update(left=LIKE, right=PLAYLIST)
        for context in ("left", "right"):
            host._spotify_command(context, dict(operation="status"))
        self.assertFalse(self.urls)
        for context in ("left", "right", "left"):
            host._spotify_command(context, dict(operation="connect", clientId="a"*32))
        await self.until(lambda: self.urls)
        self.assertEqual(len(self.urls), 1)
        def listeners(state):
            return {p["context"] for p in packets if
                    p.get("payload", {}).get("spotifyConnection", {}).get("state") == state}
        self.assertEqual(listeners("authorizing"), {"left", "right"})
        host._spotify_command("right", dict(operation="cancel"))
        self.assertEqual(listeners("cancelled"), {"left", "right"})
        self.assertFalse(self.attempt.server.sockets)

    async def test_dynamic_bind_independent_of_fixed_port(self):
        original_bind = socket.socket.bind
        for busy in (False, True):
            addresses = []
            self.urls.clear()

            def bind(sock, address):
                addresses.append(address)
                if address[1] == 8765:
                    if busy:
                        raise OSError(10048, "fixture")
                    # Modelo de porta livre, sem ocupar ou sondar a porta de terceiros.
                    address = ("127.0.0.1", 0)
                return original_bind(sock, address)

            with patch.object(socket.socket, "bind", bind):
                self.auth("a"*32, SCOPES, lambda *args: self.results.append(args)).start()
                await self.until(lambda: self.urls)
            self.assertEqual(addresses, [("127.0.0.1", 0)])
            self.attempt.cancel()
            self.assertFalse(self.attempt.server.sockets)
