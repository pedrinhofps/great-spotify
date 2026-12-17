"""Fila compartilhada, leitura deduplicada e paginação da Web API oficial."""

from collections import OrderedDict, deque
from copy import deepcopy
from dataclasses import dataclass, field
import json
from math import ceil
import re
import time
from urllib.parse import parse_qsl, urlencode, urlsplit

from gi.repository import Gio, GLib

from .spotify_credentials import SCOPES
from .spotify_http import API, HttpResult

PATH = re.compile(r"/[A-Za-z0-9_-]+(?:/[A-Za-z0-9_-]+){0,7}")
PARAMETER = re.compile(r"[A-Za-z][A-Za-z0-9_]{0,39}")
MAX_QUEUE = 24
MAX_ACTIVE = 4
MAX_CACHE = 16
MAX_WAIT = 8
MAX_REQUEST = 32768
MAX_QUERY = 8192
PAGE_PARAMETERS = frozenset({"offset", "limit", "after", "before"})


def make_url(path, query):
    if not isinstance(path, str) or len(path) > 256 or not PATH.fullmatch(path):
        raise ValueError("Endpoint inválido.")
    if query is None:
        query = {}
    if not isinstance(query, dict) or len(query) > 24:
        raise ValueError("Consulta inválida.")
    for key, value in query.items():
        if (not isinstance(key, str) or not PARAMETER.fullmatch(key)
                or type(value) not in (str, int) or len(str(value)) > 4096
                or any(ord(char) < 32 or ord(char) == 127 for char in str(value))):
            raise ValueError("Parâmetro inválido.")
    parameters = urlencode(sorted(query.items()))
    if len(parameters) > MAX_QUERY:
        raise ValueError("Consulta excede o limite.")
    return API + "/v1" + path + ("?" + parameters if parameters else "")


def next_query(url, path, initial):
    if not isinstance(url, str) or len(url) > MAX_QUERY or any(ord(char) < 32 for char in url):
        raise ValueError("Página inválida.")
    target = urlsplit(url)
    if target.scheme != "https" or target.netloc != "api.spotify.com" or target.path != "/v1" + path or target.fragment:
        raise ValueError("Página de origem inesperada.")
    pairs = parse_qsl(target.query, keep_blank_values=True, strict_parsing=True,
                      max_num_fields=24, errors="strict")
    params = dict(pairs)
    fixed = {k: str(v) for k, v in (initial or {}).items() if k not in PAGE_PARAMETERS}
    if len(pairs) != len(params) or {k: v for k, v in params.items() if k not in PAGE_PARAMETERS} != fixed:
        raise ValueError("Parâmetros de página inválidos.")
    make_url(path, params)
    return params


@dataclass(eq=False)
class Request:
    method: str
    url: str
    body: bytes | None = field(repr=False)
    scopes: frozenset
    generation: int
    ttl: float
    before_send: object = field(default=None, repr=False)
    cancel: Gio.Cancellable = field(default_factory=Gio.Cancellable)
    listeners: dict = field(default_factory=dict, repr=False)
    timer: int | None = None
    retries: int = 0
    renewed: bool = False
    cache_revision: int = 0

    def key(self):
        return self.generation, self.url, self.scopes, self.cache_revision


class SpotifyApi:
    """Retorna resultados no laço GLib. O cache é optativo, curto e somente em memória."""

    def __init__(self, session, http, clock=time.monotonic):
        self.session, self.http, self.clock = session, http, clock
        self.pending = deque()
        self.active = set()
        self.reads = {}
        self.cache = OrderedDict()
        self.cache_timer = None
        self.cache_revision = 0
        self.limited_until = 0.0
        self.quota_until = 0.0
        self.closed = False
        session.on_invalidate = self.invalidate

    def request(self, method, path, callback, *, query=None, body=None, scopes=frozenset(),
                cancel=None, cache_seconds=0, validate=None, before_send=None):
        """Valide o formato do endpoint antes de consumir os dados. Retorna cancelamento individual."""
        cancel = cancel if cancel is not None else Gio.Cancellable()

        def deliver(result):
            if result.error or validate is None:
                callback(result)
                return
            try:
                valid = validate(result.data)
            except (TypeError, ValueError, KeyError, IndexError):
                valid = False
            callback(result if valid else HttpResult(error="invalid_response"))

        try:
            if method not in ("GET", "PUT", "POST", "DELETE") or not isinstance(scopes, frozenset) or not scopes <= SCOPES:
                raise ValueError
            url = make_url(path, query)
            if body is not None:
                if method == "GET" or not isinstance(body, (dict, list)):
                    raise ValueError
                body = json.dumps(body, ensure_ascii=False, allow_nan=False).encode("utf-8")
                if len(body) > MAX_REQUEST:
                    raise ValueError
            if type(cache_seconds) not in (float, int) or not 0 <= cache_seconds <= 10:
                raise ValueError
        except (TypeError, ValueError, RecursionError, OverflowError):
            deliver(HttpResult(error="invalid_request"))
            return cancel.cancel

        generation = self.session.generation
        key = generation, url, scopes, self.cache_revision
        if self.closed or cancel.is_cancelled():
            deliver(HttpResult(error="cancelled"))
            return cancel.cancel
        tokens = self.session.tokens
        if tokens is None or not scopes <= tokens.scopes:
            deliver(HttpResult(error="unauthorized" if tokens is None else "insufficient_scope"))
            return cancel.cancel
        cached = self.cache.get(key) if method == "GET" and cache_seconds else None
        if cached and cached[0] + min(cache_seconds, cached[1]) > self.clock() and tokens.expires_at > self.session.clock() and tokens.access != self.session.rejected_access:
            self.cache.move_to_end(key)
            deliver(HttpResult(data=deepcopy(cached[2])))
            return cancel.cancel
        request = self.reads.get(key) if method == "GET" else None
        if request is not None and all(cancel.is_cancelled() for cancel, _, _ in request.listeners.values()):
            self._finish(request, HttpResult(error="cancelled"), pump=False)
            request = None
        if request is None:
            if len(self.pending) + len(self.active) >= MAX_QUEUE:
                deliver(HttpResult(error="busy"))
                return cancel.cancel
            request = Request(method, url, body, scopes, generation, cache_seconds, before_send,
                              cache_revision=self.cache_revision)
            if method == "GET":
                self.reads[key] = request
            self.pending.append(request)
        elif len(request.listeners) >= 32:
            deliver(HttpResult(error="busy"))
            return cancel.cancel
        elif cache_seconds:
            request.ttl = min(request.ttl, cache_seconds) if request.ttl else cache_seconds

        subscriber = object()

        def cancelled():
            # Gio chama handlers de cancelamento de modo síncrono. Desligue-os depois do retorno.
            GLib.idle_add(self._cancel_listener, request, subscriber)

        handler = cancel.connect(cancelled)
        request.listeners[subscriber] = cancel, handler, deliver
        self._pump()
        return cancel.cancel

    def _cancel_listener(self, request, subscriber):
        listener = request.listeners.pop(subscriber, None)
        if listener is not None:
            token, handler, callback = listener
            token.disconnect(handler)
            if not request.listeners:
                self._finish(request, HttpResult(error="cancelled"))
            callback(HttpResult(error="cancelled"))
        return GLib.SOURCE_REMOVE

    def _pump(self):
        while not self.closed and self.pending and len(self.active) < MAX_ACTIVE:
            request = self.pending.popleft()
            self.active.add(request)
            self._attempt(request)

    def _later(self, request, delay):
        def resume():
            request.timer = None
            self._attempt(request)
            return GLib.SOURCE_REMOVE
        request.timer = GLib.timeout_add(max(1, round(delay * 1000)), resume)

    def _attempt(self, request, rejected=None):
        if request not in self.active:
            return
        if not any(not cancel.is_cancelled() for cancel, _, _ in request.listeners.values()):
            self._finish(request, HttpResult(error="cancelled"))
            return
        quota_wait = self.quota_until - self.clock()
        if quota_wait > 0:
            self._finish(request, HttpResult(error="quota_exceeded", retry_after=quota_wait))
            return
        wait = self.limited_until - self.clock()
        if wait > 0:
            if wait <= MAX_WAIT and request.method == "GET" and rejected is None:
                self._later(request, wait)
            else:
                self._finish(request, HttpResult(error="rate_limited", retry_after=wait))
            return

        def ready(token, error):
            if request not in self.active:
                return
            if (not any(not cancel.is_cancelled() for cancel, _, _ in request.listeners.values())
                    or request.before_send is not None and not request.before_send()):
                self._finish(request, HttpResult(error="cancelled"))
                return
            if error:
                self._finish(request, HttpResult(error=error))
                return
            # Outra requisição pode ter atingido 429 enquanto a renovação estava em curso.
            if max(self.limited_until, self.quota_until) > self.clock():
                self._attempt(request, rejected)
                return
            self.http.request(request.method, request.url, lambda result: self._received(request, token, result),
                              cancel=request.cancel, body=request.body, access_token=token)
        self.session.access(request.scopes, ready, rejected=rejected)

    def _received(self, request, token, result):
        if request not in self.active:
            return
        if result.error == "quota_exceeded":
            # O Spotify não publica a composição dos grupos Personal. Suspenda o cliente compartilhado.
            delay = result.retry_after if result.retry_after is not None else 60
            self.quota_until = max(self.quota_until, self.clock() + delay)
        if result.error == "rate_limited":
            delay = result.retry_after if result.retry_after is not None else 1
            self.limited_until = max(self.limited_until, self.clock() + delay)
        if request.method == "GET":
            if result.error == "unauthorized" and not request.renewed:
                self.session.mark_rejected(token)
                request.renewed = True
                self._attempt(request, token)
                return
            if result.error == "unauthorized":
                self.session.reject(token)
            if result.error in ("rate_limited", "unavailable", "network", "timeout") and request.retries < 2:
                delay = max(.25 * 2 ** request.retries, self.limited_until - self.clock())
                if delay <= MAX_WAIT:
                    request.retries += 1
                    self._later(request, delay)
                    return
        else:
            # Uma escrita pode ter sido aplicada antes de uma falha de transporte.
            if result.error == "unauthorized":
                self.session.mark_rejected(token)
            self._clear_cache()
        self._finish(request, result)

    def _finish(self, request, result, *, pump=True):
        self.active.discard(request)
        if request in self.pending:
            self.pending.remove(request)
        if self.reads.get(request.key()) is request:
            self.reads.pop(request.key())
        if request.timer is not None:
            GLib.source_remove(request.timer)
            request.timer = None
        request.cancel.cancel()
        listeners, request.listeners = request.listeners, {}
        if request.generation != self.session.generation and result.error != "cancelled":
            result = HttpResult(error="stale")
        ttl = request.ttl if result.cache_seconds is None else min(request.ttl, result.cache_seconds)
        if (not result.error and ttl and request.method == "GET"
                and request.cache_revision == self.cache_revision):
            self.cache[request.key()] = self.clock(), ttl, deepcopy(result.data)
            self.cache.move_to_end(request.key())
            if len(self.cache) > MAX_CACHE:
                self.cache.popitem(last=False)
            self._schedule_expiry()
        for cancel, handler, callback in listeners.values():
            cancel.disconnect(handler)
            if cancel.is_cancelled():
                callback(HttpResult(error="cancelled"))
            elif request.generation != self.session.generation:
                callback(HttpResult(error="stale"))
            else:
                callback(HttpResult(deepcopy(result.data), result.error, result.retry_after,
                                    result.cache_seconds, result.status))
        if pump:
            self._pump()

    def pages(self, path, callback, *, query=None, scopes=frozenset(), cancel=None, max_pages=8, container=None):
        """Percorre páginas pelo 'next'. Cada invocação retorna no máximo 20 páginas."""
        cancel = cancel if cancel is not None else Gio.Cancellable()
        items, seen = [], set()
        if type(max_pages) is not int or not 1 <= max_pages <= 20:
            callback(HttpResult(error="invalid_request"))
            return cancel.cancel

        def request_page(params):
            seen.add(make_url(path, params))
            self.request("GET", path, received, query=params, scopes=scopes, cancel=cancel)

        def received(result):
            if result.error:
                callback(result)
                return
            page = result.data.get(container) if container and isinstance(result.data, dict) else result.data
            if not isinstance(page, dict) or not isinstance(page.get("items"), list) or "next" not in page:
                callback(HttpResult(error="invalid_response"))
                return
            items.extend(page["items"])
            following = page["next"]
            if following is None:
                callback(HttpResult(data=items))
                return
            try:
                params = next_query(following, path, query)
                if make_url(path, params) in seen:
                    raise ValueError
            except (TypeError, ValueError, UnicodeError):
                callback(HttpResult(error="invalid_response"))
                return
            if len(seen) >= max_pages:
                callback(HttpResult(error="response_limit"))
                return
            request_page(params)

        try:
            make_url(path, query)
        except (TypeError, ValueError, UnicodeError):
            callback(HttpResult(error="invalid_request"))
        else:
            request_page(query)
        return cancel.cancel

    def _schedule_expiry(self):
        if self.cache_timer is not None:
            GLib.source_remove(self.cache_timer)
            self.cache_timer = None
        if self.cache:
            deadline = min(stamp + ttl for stamp, ttl, _ in self.cache.values())
            delay = max(1, ceil((deadline - self.clock()) * 1000))
            self.cache_timer = GLib.timeout_add(delay, self._expire_cache)

    def _expire_cache(self):
        self.cache_timer = None
        now = self.clock()
        for key, (stamp, ttl, _) in tuple(self.cache.items()):
            if stamp + ttl <= now:
                self.cache.pop(key)
        self._schedule_expiry()
        return GLib.SOURCE_REMOVE

    def _clear_cache(self):
        self.cache_revision += 1
        self.cache.clear()
        self._schedule_expiry()

    def invalidate(self):
        self._clear_cache()
        outstanding = set(self.pending) | self.active
        for request in outstanding:
            self._finish(request, HttpResult(error="stale"), pump=False)
        self._pump()

    def close(self):
        self.closed = True
        self.invalidate()
