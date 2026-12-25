"""Retorno PKCE de uso único sem depender do laço do GLib."""
import asyncio
from contextlib import suppress
import errno
import os
import secrets
import socket

import h11

from .spotify_oauth import (AUTHORIZATION_SECONDS, CALLBACK, CALLBACK_SCRIPT, LOOPBACK,
                            SCRIPT_HASH, authorization_url, callback_values)


def launch(url):
    os.startfile(url)


class Authorization:
    def __init__(self, client_id, scopes, done, *, timeout=AUTHORIZATION_SECONDS, browser=launch):
        self.client_id, self.scopes, self.done = client_id, scopes, done
        self.port, self.timeout, self.browser = 0, timeout, browser
        self.verifier, self.state = secrets.token_urlsafe(64), secrets.token_urlsafe(32)
        self.server = self.timer = self.starting = None
        self.redirect_uri = ""
        self.clients = set()

    def start(self):
        if self.done and self.starting is None:
            self.starting = asyncio.create_task(self._start())

    async def _start(self):
        sock = None
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            # A URI do Dashboard é fixa. Com PKCE o mesmo caminho em loopback
            # aceita a porta efêmera do socket que o asyncio vai atender.
            sock.bind((LOOPBACK, 0))
            self.port = sock.getsockname()[1]
            self.redirect_uri = f"http://{LOOPBACK}:{self.port}{CALLBACK}"
            self.server = await asyncio.start_server(self._accept, sock=sock, limit=8192)
        except asyncio.CancelledError:
            raise
        except OSError as exc:
            number = getattr(exc, "winerror", None) or exc.errno
            if number in (10048, errno.EADDRINUSE):
                self.cancel("loopback_busy")
            elif number in (10013, errno.EACCES):
                self.cancel("loopback_denied")
            else:
                self.cancel("listener_failed")
            return
        except (RuntimeError, ValueError):
            self.cancel("listener_failed")
            return
        finally:
            if sock is not None and self.server is None:
                sock.close()
        loop = asyncio.get_running_loop()
        self.deadline = loop.time() + self.timeout
        self.timer = loop.call_at(self.deadline, self.cancel, "expired")
        try:
            self.browser(authorization_url(self.client_id, self.redirect_uri, self.scopes, self.state, self.verifier))
        except (OSError, ValueError, RuntimeError):
            self.cancel("browser_failed")

    def _accept(self, reader, writer):
        if not self.done or len(self.clients) >= 8:
            writer.close()
            return
        task = asyncio.create_task(self._receive(reader, writer))
        self.clients.add(task)
        task.add_done_callback(self.clients.discard)
        task.add_done_callback(lambda _: writer.close())

    async def _receive(self, reader, writer):
        try:
            data = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), 3)
            conn = h11.Connection(h11.SERVER)
            conn.receive_data(data)
            request = conn.next_event()
            if not isinstance(request, h11.Request):
                return
            target, _, query = request.target.decode("ascii").partition("?")
            values = None
            if (self.done and asyncio.get_running_loop().time() < self.deadline and request.method == b"GET"
                    and target == CALLBACK and dict(request.headers).get(b"host") == f"{LOOPBACK}:{self.port}".encode()):
                values = callback_values(query, self.state)
            msg = ("Retorno recebido. Volte ao Great Spotify." if values
                   else "Retorno de autorização inválido ou já usado.")
            html = f"<!doctype html><meta charset=utf-8><p>{msg}</p><script>{CALLBACK_SCRIPT}</script>".encode()
            status = "200 OK" if values else "400 Bad Request"
            if values:
                kind, value = values
                self._complete(value if kind == "error" else "", value if kind == "code" else None)
            writer.write((f"HTTP/1.1 {status}\r\nCache-Control: no-store\r\nReferrer-Policy: no-referrer\r\n"
                          "X-Content-Type-Options: nosniff\r\nContent-Type: text/html; charset=utf-8\r\n"
                          f"Content-Security-Policy: default-src 'none'; script-src 'sha256-{SCRIPT_HASH}'; "
                          f"frame-ancestors 'none'\r\nContent-Length: {len(html)}\r\nConnection: close\r\n\r\n"
                          ).encode() + html)
            await asyncio.wait_for(writer.drain(), 1)
        except (OSError, ValueError, asyncio.IncompleteReadError, asyncio.LimitOverrunError, h11.ProtocolError):
            pass
        finally:
            writer.close()
            with suppress(OSError):
                await writer.wait_closed()

    def cancel(self, error="cancelled"):
        self._complete(error, None)

    def _complete(self, error, code):
        if self.done is None:
            return
        done, self.done = self.done, None
        if self.timer:
            self.timer.cancel()
        if self.server:
            self.server.close()
        for task in (*self.clients, self.starting):
            if task and task is not asyncio.current_task():
                task.cancel()
        verifier, self.verifier, self.state = self.verifier, "", ""
        done(error, code, verifier if code else None, self.redirect_uri)
