"""Transporte real até o loopback. Sem enviar credenciais para a internet."""
import asyncio
import ssl
import unittest
import sys

if sys.platform != "win32":
    raise unittest.SkipTest("Transporte do laboratório Windows")

from gi.repository import Gio
from great_spotify.spotify_models import API
from great_spotify.windows_http import SpotifyHttp


class Transport(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.http = SpotifyHttp()
        self.server = await asyncio.start_server(self.serve, "127.0.0.1", 0)
        self.port = self.server.sockets[0].getsockname()[1]
        self.http._open = lambda host: asyncio.open_connection("127.0.0.1", self.port)
        self.status = 200
        self.body = b"{}"
        self.packets = 0

    async def asyncTearDown(self):
        await self.http.aclose()
        self.server.close()
        await self.server.wait_closed()
        self.assertFalse(self.http.tasks)

    async def serve(self, reader, writer):
        try:
            if not await reader.readline():
                return
            self.packets += 1
            await reader.readuntil(b"\r\n\r\n")
            if self.body is None:
                await reader.read()
                return
            writer.write(f"HTTP/1.1 {self.status} Test\r\nContent-Type: application/json\r\n"
                         f"Retry-After: 13\r\nContent-Length: {len(self.body)}\r\n\r\n".encode() + self.body)
            await writer.drain()
        finally:
            writer.close()

    def call(self, method="GET", **kw):
        done = asyncio.get_running_loop().create_future()
        self.http.request(method, kw.pop("url", API + "/v1/me"), done.set_result,
                          cancel=kw.pop("cancel", Gio.Cancellable()), **kw)
        return done

    async def test_status(self):
        for self.status, error in [(200, ""), (302, "invalid_response"), (400, "invalid_request"),
                                   (401, "unauthorized"), (403, "forbidden"), (404, "not_found"),
                                   (503, "unavailable"), (504, "timeout"), (429, "rate_limited")]:
            result = await self.call()
            self.assertEqual(result.error, error)
        self.assertEqual(result.retry_after, 13)
        self.body = b'{"error":{"reason":"QUOTA_EXCEEDED"}}'
        self.assertEqual((await self.call()).error, "quota_exceeded")
        self.status = 403
        self.body = b'{"error":{"reason":"PREMIUM_REQUIRED"}}'
        self.assertEqual((await self.call()).error, "premium")
        self.status = 200
        self.body = b"not-json"
        self.assertEqual((await self.call()).error, "invalid_response")

    async def test_cancel_and_dispatch(self):
        self.assertEqual((await self.call(url="http://localhost/")).error, "invalid_request")
        self.assertEqual((await self.call("PUT", before_send=lambda: False)).error, "cancelled")
        self.assertEqual(self.packets, 0)
        self.body = None
        cancel = Gio.Cancellable()
        done = self.call(cancel=cancel)
        await asyncio.sleep(.03)
        cancel.cancel()
        self.assertEqual((await done).error, "cancelled")
        self.http.timeout = .06
        self.assertEqual((await self.call("PUT")).error, "timeout")
        self.assertEqual(self.packets, 2)

    async def test_dns_and_tls(self):
        async def offline(host):
            raise OSError()
        self.http._open = offline
        self.assertEqual((await self.call()).error, "network")
        ctx = ssl.create_default_context()
        self.assertTrue(ctx.check_hostname)
        self.assertEqual(ctx.verify_mode, ssl.CERT_REQUIRED)
