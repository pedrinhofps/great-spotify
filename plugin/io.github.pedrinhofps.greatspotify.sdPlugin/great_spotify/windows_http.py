"""HTTP/1.1 assíncrono. TLS do Python, enquadramento h11, sem proxy nem redireção."""
import asyncio
from contextlib import suppress
import ssl
from urllib.parse import urlsplit

import h11

from .spotify_models import ACCOUNTS, API, HttpResult, spotify_artwork_url
from .spotify_response import (HTTP_STATUS, MAX_RESPONSE, MAX_TOKEN_RESPONSE, cache_lifetime,
                               decode_response, retry_after)


class SpotifyHttp:
    dispatch_guard = True

    def __init__(self, timeout=8):
        self.timeout = timeout
        self.tasks = set()
        self.slots = asyncio.Semaphore(6)
        self.context = None
        self.closed = False

    def request(self, method, url, callback, *, cancel, body=None, form=False, access_token=None,
                before_send=None):
        token = url == ACCOUNTS + "/api/token" and method == "POST" and form and access_token is None
        if not token and not (url.startswith(API + "/v1/") and not form):
            callback(HttpResult(error="invalid_request"))
            return
        if self.closed or cancel.is_cancelled():
            callback(HttpResult(error="cancelled"))
            return
        headers = {"Accept": "application/json"}
        if access_token is not None:
            headers["Authorization"] = "Bearer " + access_token
        if body is not None:
            headers["Content-Type"] = "application/x-www-form-urlencoded" if form else "application/json"

        async def run():
            async with asyncio.timeout(self.timeout):
                return await self._exchange(method, url, headers, body, MAX_TOKEN_RESPONSE if token
                                            else MAX_RESPONSE, before_send=before_send)

        def finish(task):
            self.tasks.discard(task)
            cancel.disconnect(handler)
            try:
                result = task.result()
            except asyncio.CancelledError:
                result = HttpResult(error="cancelled")
            except TimeoutError:
                result = HttpResult(error="timeout")
            except OSError:
                result = HttpResult(error="network")
            except (ValueError, h11.ProtocolError, UnicodeError, RecursionError):
                result = HttpResult(error="invalid_response")
            callback(HttpResult(error="cancelled") if cancel.is_cancelled() else result)

        task = asyncio.create_task(run())
        self.tasks.add(task)
        handler = cancel.connect(task.cancel)
        task.add_done_callback(finish)

    async def cover(self, url):
        if self.closed or not url or spotify_artwork_url(url) != url:
            return None
        try:
            async with asyncio.timeout(5):
                result = await self._exchange("GET", url, {}, None, 4 << 20, image=True)
                return result.data
        except (OSError, ValueError, h11.ProtocolError):
            return None

    async def _open(self, host):
        if self.context is None:
            self.context = await asyncio.to_thread(ssl.create_default_context)
        return await asyncio.open_connection(host, 443, ssl=self.context, server_hostname=host)

    async def _exchange(self, method, url, headers, body, limit, *, before_send=None, image=False):
        parsed = urlsplit(url)
        host = parsed.hostname
        target = parsed.path + ("?" + parsed.query if parsed.query else "")
        headers.update(Host=host, Connection="close")
        if body is not None or method in ("PUT", "POST"):
            headers["Content-Length"] = str(len(body or b""))
        client = h11.Connection(h11.CLIENT)
        packet = client.send(h11.Request(method=method, target=target, headers=list(headers.items())))
        if body:
            packet += client.send(h11.Data(data=body))
        packet += client.send(h11.EndOfMessage())
        async with self.slots:
            reader, writer = await self._open(host)
            try:
                # O alvo pode mudar durante DNS ou o handshake TLS.
                if before_send and not before_send():
                    return HttpResult(error="cancelled")
                writer.write(packet)
                await writer.drain()
                return await self._read(client, reader, method, limit, image)
            finally:
                writer.close()
                with suppress(OSError, TimeoutError):
                    await asyncio.wait_for(writer.wait_closed(), .25)

    @staticmethod
    async def _read(client, reader, method, limit, image):
        data = bytearray()
        status = 0
        headers = {}
        while True:
            event = client.next_event()
            if event is h11.NEED_DATA:
                client.receive_data(await reader.read(16384))
            elif isinstance(event, h11.Response):
                status = event.status_code
                headers = {k.decode("ascii"): v.decode("latin1") for k, v in event.headers}
                if status in (204, 205):
                    return HttpResult(status=status)
                if status == 429:
                    limit = MAX_TOKEN_RESPONSE
                elif status not in (400, 403) and not 200 <= status < 300:
                    return HttpResult(error=HTTP_STATUS.get(status, "unavailable" if 500 <= status < 600
                                                           else "invalid_response"), status=status)
            elif isinstance(event, h11.Data):
                data.extend(event.data)
                if len(data) > limit:
                    if status == 429:
                        break
                    return HttpResult(error="response_limit")
            elif isinstance(event, h11.EndOfMessage):
                break
            elif not isinstance(event, h11.InformationalResponse) or event.status_code == 101:
                return HttpResult(error="invalid_response")

        kind = headers.get("content-type", "")
        if image:
            if status == 200 and kind.split(";")[0].lower() in ("image/jpeg", "image/png", "image/webp"):
                return HttpResult(data=bytes(data))
            return HttpResult(error="invalid_response")
        if status == 200 and not data and method in ("PUT", "DELETE"):
            return HttpResult(status=status)
        try:
            value = decode_response(data, kind)
        except (ValueError, RecursionError):
            value = None
        error = value.get("error") if isinstance(value, dict) else None
        reason = error.get("reason") if isinstance(error, dict) else None
        if status == 429:
            return HttpResult(error="quota_exceeded" if reason == "QUOTA_EXCEEDED" else "rate_limited",
                              retry_after=retry_after(headers.get("retry-after")), status=status)
        if status == 400:
            return HttpResult(error="invalid_grant" if error == "invalid_grant" else "invalid_request", status=status)
        if status == 403:
            return HttpResult(error={"PREMIUM_REQUIRED": "premium", "INSUFFICIENT_SCOPE": "insufficient_scope",
                                     "NO_ACTIVE_DEVICE": "not_found"}.get(reason, "forbidden")
                              if isinstance(reason, str) else "forbidden", status=status)
        if value is None:
            return HttpResult(error="invalid_response")
        return HttpResult(data=value, status=status, cache_seconds=cache_lifetime(headers.get("cache-control")))

    async def aclose(self):
        self.closed = True
        for task in self.tasks:
            task.cancel()
        await asyncio.gather(*self.tasks, return_exceptions=True)
