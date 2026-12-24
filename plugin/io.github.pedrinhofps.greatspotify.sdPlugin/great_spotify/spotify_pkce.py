"""Autorização OAuth pelo navegador, com callback de uso único no loopback."""

import secrets
from .spotify_http import ACCOUNTS
from gi.repository import Gio, GLib, Soup
from .spotify_oauth import (AUTHORIZATION_SECONDS, CALLBACK, CALLBACK_SCRIPT, LOOPBACK, PORT,
                            REDIRECT_URI, SCRIPT_HASH, authorization_url, callback_values, challenge)


class Authorization:
    def __init__(self, client_id, scopes, done, *, port=PORT, timeout=AUTHORIZATION_SECONDS,
                 browser=Gio.AppInfo.launch_default_for_uri_async):
        self.client_id = client_id
        self.scopes = scopes
        self.done = done
        self.port = port
        self.timeout = timeout
        self.browser = browser
        self.redirect_uri = f"http://{LOOPBACK}:{port}{CALLBACK}"
        self.verifier = secrets.token_urlsafe(64)
        self.state = secrets.token_urlsafe(32)
        self.server = None
        self.source = None
        self.accepted = None
        self.deadline = None
        self.browser_cancel = Gio.Cancellable()

    def start(self):
        server = Soup.Server()
        address = Gio.InetSocketAddress.new_from_string(LOOPBACK, self.port)
        try:
            server.listen(address, 0)
        except GLib.Error as exc:
            busy = exc.matches(Gio.io_error_quark(), Gio.IOErrorEnum.ADDRESS_IN_USE)
            self._complete("port_busy" if busy else "listener_failed")
            return
        self.server = server
        server.add_handler(None, self._receive)
        server.connect("request-finished", self._response_done)
        server.connect("request-aborted", self._response_done)
        self.deadline = GLib.get_monotonic_time() + self.timeout * GLib.USEC_PER_SEC
        self.source = GLib.timeout_add(self.timeout * 1000, self._expired)
        url = authorization_url(self.client_id, self.redirect_uri, self.scopes, self.state, self.verifier)
        try:
            self.browser(url, None,
                         self.browser_cancel, self._browser_result)
        except (GLib.Error, OSError):
            self.cancel("browser_failed")

    def _browser_result(self, _source, result):
        try:
            Gio.AppInfo.launch_default_for_uri_finish(result)
        except GLib.Error:
            if self.done is not None and self.accepted is None:
                self.cancel("browser_failed")

    def _receive(self, _server, message, path, _query):
        headers = message.get_request_headers()
        valid_target = (message.get_method() == "GET" and path == CALLBACK
                        and headers.get_one("Host") == f"{LOOPBACK}:{self.port}"
                        and message.get_uri().get_path() == CALLBACK)
        values = None
        expired = GLib.get_monotonic_time() >= self.deadline
        if valid_target and self.accepted is None and not expired:
            values = callback_values(message.get_uri().get_query(), self.state)
        response_headers = message.get_response_headers()
        response_headers.replace("Cache-Control", "no-store")
        response_headers.replace("Referrer-Policy", "no-referrer")
        response_headers.replace("X-Content-Type-Options", "nosniff")
        response_headers.replace("Content-Security-Policy",
                                 f"default-src 'none'; script-src 'sha256-{SCRIPT_HASH}'; frame-ancestors 'none'")
        if valid_target and self.accepted is not None:
            message.set_status(409, None)
            text = "Retorno já recebido. Acompanhe a conexão no Great Spotify."
        elif valid_target and expired:
            message.set_status(410, None)
            text = "A autorização expirou. Inicie uma nova tentativa no Great Spotify."
        elif values is None:
            message.set_status(400, None)
            text = "Retorno de autorização inválido ou já usado."
        else:
            self.accepted = message, values
            message.set_status(200, None)
            text = "Retorno recebido. Acompanhe a conexão no Great Spotify e feche esta página."
        message.set_response("text/html; charset=utf-8", Soup.MemoryUse.COPY,
                             f"<!doctype html><meta charset=utf-8><title>Great Spotify</title>"
                             f"<p>{text}</p><script>{CALLBACK_SCRIPT}</script>".encode())

    def _response_done(self, _server, message):
        if self.accepted is not None and self.accepted[0] == message:
            # A resposta HTTP pode falhar depois de o código já ter sido validado.
            GLib.idle_add(self._finish_accepted)

    def _finish_accepted(self):
        if self.accepted is not None:
            _, (kind, value) = self.accepted
            self._complete(value if kind == "error" else "", value if kind == "code" else None)
        return GLib.SOURCE_REMOVE

    def _expired(self):
        self.source = None
        if self.accepted is not None:
            self._finish_accepted()
        else:
            self.cancel("expired")
        return GLib.SOURCE_REMOVE

    def cancel(self, error="cancelled"):
        self._complete(error)

    def _complete(self, error, code=None):
        if self.done is None:
            return
        done, self.done = self.done, None
        self.accepted = None
        if self.source is not None:
            GLib.source_remove(self.source)
            self.source = None
        if self.server is not None:
            server, self.server = self.server, None
            server.disconnect()
        self.browser_cancel.cancel()
        verifier, self.verifier = self.verifier, ""
        self.state = ""
        done(error, code, verifier if code else None, self.redirect_uri)
