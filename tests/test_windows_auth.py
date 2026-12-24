"""OAuth PKCE e DPAPI em perfis descartáveis."""
import asyncio
from pathlib import Path
import subprocess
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
        self.attempt = Authorization(*args, browser=self.urls.append, port=0, **kwargs)
        return self.attempt

    async def visit(self, query):
        port = self.attempt.port
        reader, writer = await asyncio.open_connection("127.0.0.1", port)
        writer.write(f"GET /callback?{query} HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\n\r\n".encode())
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
        self.assertFalse(self.results)
        response = await self.visit("code=synthetic&state=" + self.attempt.state)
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
