"""Transporte assíncrono de JSON. Diagnósticos usam códigos fixos, sem conteúdo remoto."""

from dataclasses import dataclass, field
from datetime import timezone
from email.utils import parsedate_to_datetime
import json
import time

import gi

gi.require_version("Soup", "3.0")
from gi.repository import Gio, GLib, Soup

ACCOUNTS = "https://accounts.spotify.com"
API = "https://api.spotify.com"
HTTP_STATUS = {400: "invalid_request", 401: "unauthorized", 403: "forbidden",
               404: "not_found", 408: "timeout", 504: "timeout", 429: "rate_limited"}
MAX_RESPONSE = 1024 * 1024
MAX_TOKEN_RESPONSE = 32 * 1024


@dataclass(frozen=True)
class HttpResult:
    data: object = field(default=None, repr=False)
    error: str = ""
    retry_after: float | None = None
    cache_seconds: int | None = None
    status: int | None = None


def retry_after(value, now=time.time):
    if not value:
        return None
    if value.isascii() and value.isdigit():
        return float(int(value)) if len(value) <= 12 else float("inf")
    try:
        instant = parsedate_to_datetime(value)
        if instant.tzinfo is None:
            instant = instant.replace(tzinfo=timezone.utc)
        return max(0.0, instant.timestamp() - now())
    except (TypeError, ValueError, OverflowError):
        return None


def cache_lifetime(value):
    lifetime = None
    for directive in (value or "").lower().split(","):
        name, _, argument = directive.strip().partition("=")
        if name in ("no-store", "no-cache"):
            return 0
        if name == "max-age":
            argument = argument.strip('"')
            if not argument.isascii() or not argument.isdigit() or len(argument) > 12:
                return 0
            age = int(argument)
            lifetime = age if lifetime is None else min(lifetime, age)
    return lifetime


def reject_constant(_value):
    raise ValueError("Constante JSON inválida.")


def decode_response(payload, content_type):
    if content_type.split(";", 1)[0].strip().lower() != "application/json":
        raise ValueError("Tipo de resposta inválido.")
    result = json.loads(payload.decode("utf-8"), parse_constant=reject_constant)
    if not isinstance(result, (dict, list)):
        raise ValueError("Formato de resposta inválido.")
    return result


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
