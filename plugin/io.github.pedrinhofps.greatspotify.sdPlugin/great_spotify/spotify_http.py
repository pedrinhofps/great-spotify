"""Transporte assíncrono de JSON. Diagnósticos usam códigos fixos, sem conteúdo remoto."""

import gi

gi.require_version("Soup", "3.0")
from gi.repository import Gio, GLib, Soup

from .spotify_models import ACCOUNTS, API, HttpResult

from .spotify_response import (HTTP_STATUS, MAX_RESPONSE, MAX_TOKEN_RESPONSE, cache_lifetime,
                               decode_response, retry_after)


class SpotifyHttp:
    def __init__(self, *, timeout=8, message_factory=Soup.Message.new):
        self.session = Soup.Session(timeout=timeout, max_conns=6, max_conns_per_host=4)
        self.timeout = timeout
        self.message_factory = message_factory

    def request(self, method, url, callback, *, cancel, body=None, form=False, access_token=None):
        """Aceita somente os dois destinos oficiais. Nunca segue redirecionamentos."""
        token_request = url == ACCOUNTS + "/api/token" and method == "POST" and form
        if not token_request and not (url.startswith(API + "/v1/") and not form):
            callback(HttpResult(error="invalid_request"))
            return
        message = self.message_factory(method, url)
        if message is None:
            callback(HttpResult(error="invalid_request"))
            return
        message.add_flags(Soup.MessageFlags.NO_REDIRECT)
        if method != "GET":
            message.add_flags(Soup.MessageFlags.NEW_CONNECTION)
        headers = message.get_request_headers()
        headers.replace("Accept", "application/json")
        if access_token is not None:
            headers.replace("Authorization", "Bearer " + access_token)
        if body is not None:
            content_type = "application/x-www-form-urlencoded" if form else "application/json"
            message.set_request_body_from_bytes(content_type, GLib.Bytes.new(body))

        limit = MAX_TOKEN_RESPONSE if token_request else MAX_RESPONSE
        io_cancel = Gio.Cancellable()
        cancel_id = cancel.connect(io_cancel.cancel)
        if cancel.is_cancelled():
            io_cancel.cancel()
        timeout_id = GLib.timeout_add_seconds(self.timeout, self._timeout, io_cancel)
        stream = None
        data = bytearray()
        response_status = 0
        response_type = ""
        rate = None
        cache_seconds = None

        def transport_error(error):
            timed_out = io_cancel.is_cancelled() or error.matches(Gio.io_error_quark(), Gio.IOErrorEnum.TIMED_OUT)
            return HttpResult(error="timeout" if timed_out else "network")

        def finish(result):
            if stream is not None:
                stream.close_async(GLib.PRIORITY_DEFAULT, None, None)
            cancel.disconnect(cancel_id)
            removed = GLib.MainContext.default().find_source_by_id(timeout_id)
            if removed is not None:
                removed.destroy()
            callback(HttpResult(error="cancelled") if cancel.is_cancelled() else result)

        def rate_result(value=None):
            item = value.get("error") if isinstance(value, dict) else None
            reason = item.get("reason") if isinstance(item, dict) else None
            return HttpResult(error="quota_exceeded" if reason == "QUOTA_EXCEEDED" else "rate_limited",
                              retry_after=rate)

        def consume(source, handle):
            try:
                chunk = source.read_bytes_finish(handle).get_data()
            except GLib.Error as error:
                finish(rate_result() if response_status == 429 else transport_error(error))
                return
            data.extend(chunk)
            if len(data) > limit:
                finish(rate_result() if response_status == 429 else HttpResult(error="response_limit"))
            elif chunk:
                read()
            else:
                try:
                    value = decode_response(data, response_type)
                except (ValueError, UnicodeError, RecursionError):
                    value = None
                if response_status == 429:
                    finish(rate_result(value))
                elif response_status == 400:
                    error = ("invalid_grant" if isinstance(value, dict)
                             and value.get("error") == "invalid_grant" else "invalid_request")
                    finish(HttpResult(error=error))
                elif method in ("PUT", "DELETE") and response_status == 200 and not data:
                    finish(HttpResult(status=response_status))
                elif value is None:
                    finish(HttpResult(error="invalid_response"))
                else:
                    finish(HttpResult(data=value, cache_seconds=cache_seconds, status=response_status))

        def read():
            count = min(16384, limit + 1 - len(data))
            stream.read_bytes_async(count, GLib.PRIORITY_DEFAULT, io_cancel, consume)

        def opened(session, handle):
            nonlocal stream, response_status, response_type, rate, limit, cache_seconds
            try:
                stream = session.send_finish(handle)
            except GLib.Error as error:
                finish(transport_error(error))
                return
            response_status = message.get_status()
            response_headers = message.get_response_headers()
            cache_seconds = cache_lifetime(response_headers.get_list("Cache-Control"))
            if response_status in (204, 205):
                finish(HttpResult(status=response_status))
            elif response_status == 429:
                rate = retry_after(response_headers.get_one("Retry-After"))
                limit = MAX_TOKEN_RESPONSE
                response_type = response_headers.get_one("Content-Type") or ""
                if response_headers.get_content_length() > limit:
                    finish(rate_result())
                else:
                    read()
            elif (200 <= response_status < 300) or (token_request and response_status == 400):
                response_type = response_headers.get_one("Content-Type") or ""
                if response_headers.get_content_length() > limit:
                    finish(HttpResult(error="response_limit"))
                else:
                    read()
            else:
                finish(HttpResult(error=HTTP_STATUS.get(
                    response_status, "unavailable" if 500 <= response_status < 600 else "invalid_response")))

        self.session.send_async(message, GLib.PRIORITY_DEFAULT, io_cancel, opened)

    @staticmethod
    def _timeout(cancel):
        cancel.cancel()
        return GLib.SOURCE_REMOVE
