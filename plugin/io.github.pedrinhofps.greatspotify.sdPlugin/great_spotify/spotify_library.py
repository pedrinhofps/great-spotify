"""Estado efêmero da biblioteca autorizada, compartilhado por todas as superfícies."""

from dataclasses import dataclass
from hashlib import sha256
from math import ceil
import re
import time
from urllib.parse import urlsplit

from gi.repository import Gio

from .mpris_state import Playback, is_spotify
from .spotify_models import HttpResult

READ = frozenset({"user-library-read"})
WRITE = frozenset({"user-library-modify"})
TOGGLE = READ | WRITE
TRACK_URI = re.compile(r"spotify:track:([a-zA-Z0-9]{22})")
TRACK_LINK = re.compile(r"/track/([a-zA-Z0-9]{22})")
TRACK_PATH = re.compile(r"/com/spotify/track/([a-zA-Z0-9]{22})")
ACCOUNT_ID = re.compile(r"[a-zA-Z0-9_-]{1,128}")
POLL_SECONDS = 60
RETRY_SECONDS = 30

LABELS = {
    "on": "Curtida",
    "off": "Não curtida",
    "loading": "Consultando biblioteca…",
    "working": "Alteração em andamento…",
    "no_music": "Sem música",
    "unavailable": "Spotify indisponível",
    "unsupported": "Faixa Spotify não identificada",
    "unauthorized": "Conecte a conta Spotify",
    "denied": "Autorização recusada",
    "expired": "Autorização expirada",
    "revoked": "Sessão revogada ou inválida",
    "insufficient_scope": "Autorize o acesso à biblioteca",
    "forbidden": "Acesso à biblioteca negado",
    "connection": "Falha na conexão com a biblioteca",
    "rate_limited": "Limite de solicitações Spotify",
    "quota_exceeded": "Cota da API esgotada",
    "consent_failed": "Não foi possível salvar a preferência de Curtir.",
    "account": "Confirme a conta da biblioteca",
    "unconfirmed": "Alteração sem confirmação",
}


def track_uri(state):
    if not is_spotify(state.player) or state.playback not in (Playback.PLAYING, Playback.PAUSED):
        return ""
    track = state.track
    by_path = TRACK_PATH.fullmatch(track.track_id)
    match = TRACK_URI.fullmatch(track.url)
    if (not match and track.url.startswith("https://open.spotify.com/")
            and not any(ord(character) <= 32 or ord(character) == 127 for character in track.url)):
        try:
            link = urlsplit(track.url)
            if link.netloc == "open.spotify.com" and not link.fragment:
                match = TRACK_LINK.fullmatch(link.path)
        except ValueError:
            return ""
    if track.url and (not match or by_path and match[1] != by_path[1]):
        return ""
    match = match or by_path
    return "spotify:track:" + match[1] if match else ""


def target_for(media, state):
    if media is None or not is_spotify(state.player) or state.playback is Playback.UNAVAILABLE:
        return "unavailable", None
    if not state.has_media or state.playback is Playback.STOPPED:
        return "no_music", None
    uri = track_uri(state)
    owner = media.owner_for(state) if uri else ""
    return ("loading", (owner, uri)) if owner else ("unsupported", None)


def read_result(value):
    return isinstance(value, list) and len(value) == 1 and type(value[0]) is bool


def library_error(error):
    if error in ("unauthorized", "insufficient_scope", "forbidden", "rate_limited", "quota_exceeded"):
        return error
    return "connection"


@dataclass
class Reading:
    state: str = "loading"
    due: float = 0
    cancel: Gio.Cancellable | None = None


@dataclass
class Mutation:
    generation: int
    done: object


class SpotifyLibrary:
    def __init__(self, api, session, schedule, clock=time.monotonic):
        self.identity = None
        self.api, self.session, self.schedule, self.clock = api, session, schedule, clock
        self.on_change = lambda: None
        self.session.on_session_change = self.invalidate
        self.targets = set()
        self.readings = {}
        self.operations = {}
        self.timer = None
        self.deadline = None
        self.account = None
        self.confirmed = False
        self.account_request = None
        self.account_retry = None
        self.account_due = 0
        self.account_error = ""

    def _permission(self, scopes):
        tokens = self.session.tokens
        if tokens is None:
            state = self.session.state
            if state in ("denied", "expired"):
                return state
            return "revoked" if state == "unauthorized" else "unauthorized"
        if not scopes <= tokens.scopes:
            return "insufficient_scope"
        return ""

    def set_targets(self, targets):
        targets = {target for target in targets if target is not None}
        previous, self.targets = self.targets, targets
        live = {uri for _, uri in targets}
        retained = {uri for _, uri in previous & targets}
        for uri in self.readings.keys() - retained:
            self._drop(uri)
        if targets:
            self.session.initialize()
        for uri in live:
            self.readings.setdefault(uri, Reading())
        self.sync()

    def _drop(self, uri):
        reading = self.readings.pop(uri)
        if reading.cancel is not None:
            reading.cancel.cancel()

    def state_for(self, target):
        if target not in self.targets:
            return "loading"
        auth = self._permission(READ)
        uri = target[1]
        if auth:
            return auth
        if uri in self.operations:
            return "working"
        return self.readings[uri].state

    def sync(self):
        now = self.clock()
        permission = self._permission(READ)
        if not permission:
            for uri, reading in tuple(self.readings.items()):
                if uri not in self.operations and reading.cancel is None and reading.due <= now:
                    self._read_active(uri, reading)
        self._schedule()

    def _schedule(self):
        deadline = None
        if not self._permission(READ):
            deadline = min((reading.due for uri, reading in self.readings.items()
                            if reading.cancel is None and uri not in self.operations), default=None)
        if deadline == self.deadline:
            return
        if self.timer is not None:
            self.timer()
        self.timer, self.deadline = None, deadline
        if deadline is not None:
            delay = ceil(min(86400, max(.001, deadline - self.clock())))
            self.timer = self.schedule(delay, self._tick)

    def _tick(self):
        self.timer, self.deadline = None, None
        self.sync()

    def _contains(self, uri, callback, cancel=None):
        self.api.request("GET", "/me/library/contains", callback, query={"uris": uri}, scopes=READ,
                         cancel=cancel, validate=read_result)

    def _read_active(self, uri, reading):
        cancel = reading.cancel = Gio.Cancellable()

        def received(result):
            if self.readings.get(uri) is not reading or reading.cancel is not cancel:
                return
            reading.cancel = None
            self._observe(reading, result)
            self._schedule()
            self.on_change()

        self._contains(uri, received, cancel)

    def _observe(self, reading, result):
        reading.state = library_error(result.error) if result.error else "on" if result.data[0] else "off"
        # Apenas a projeção ativa. Nenhum resultado de biblioteca entra no cache HTTP.
        delay = RETRY_SECONDS if result.error else POLL_SECONDS
        reading.due = self.clock() + max(delay, result.retry_after or 0)

    def request_account(self):
        if self._permission(frozenset()) or self.account is not None or self.account_request is not None:
            return
        if self.clock() < self.account_due:
            return
        if self.account_retry is not None:
            self.account_retry()
            self.account_retry = None
        cancel = self.account_request = Gio.Cancellable()

        def valid(data):
            return (isinstance(data, dict) and data.get("type") == "user"
                    and isinstance(data.get("account_id"), str) and ACCOUNT_ID.fullmatch(data["account_id"]))

        def received(result):
            if self.account_request is not cancel:
                return
            self.account_request = None
            if not result.error:
                identity = result.data["account_id"]
                name = result.data.get("display_name")
                name = "".join(char for char in name[:80] if char.isprintable()) if isinstance(name, str) else ""
                self.account = {"id": identity, "name": name}
                self.confirmed = not self._permission(TOGGLE) and self._consent_path(identity).is_file()
                self.account_error = ""
            else:
                delay = max(RETRY_SECONDS, result.retry_after or 0)
                self.account_due = self.clock() + delay
                if delay <= 86400 and result.error in ("timeout", "network", "unavailable", "rate_limited", "busy"):
                    def retry():
                        self.account_retry = None
                        self.on_change()
                    self.account_retry = self.schedule(ceil(delay), retry)
                self.account_error = library_error(result.error)
            self.on_change()

        self.api.request("GET", "/me", received, cancel=cancel, validate=valid)

    def _consent_path(self, identity):
        key = sha256((self.session.config.client_id + "/" + identity).encode()).hexdigest()
        return self.session.file.path.parent / ("library-consent-" + key)

    def confirm(self, identity, generation, enabled=True):
        if (self.account is not None and identity == self.account["id"]
                and type(generation) is int and generation == self.session.generation
                and not self._permission(TOGGLE)):
            path = self._consent_path(identity)
            try:
                if enabled:
                    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
                    path.touch(mode=0o600)
                else:
                    path.unlink(missing_ok=True)
            except OSError:
                if not enabled:
                    self.confirmed = False
                self.account_error = "consent_failed"
            else:
                self.account_error = ""
                self.confirmed = enabled
            self.on_change()

    def status(self):
        return {"account": dict(self.account) if self.account else None, "generation": self.session.generation,
                "confirmed": self.confirmed, "accountError": LABELS.get(self.account_error, "")}

    def busy(self, target):
        return target[1] in self.operations

    def toggle(self, target, still_current, done):
        permission = self._permission(TOGGLE)
        if permission:
            done(permission)
            return
        if not self.confirmed:
            self.request_account()
            done("account")
            return
        _, uri = target
        if uri in self.operations:
            return
        binding = self.identity() if self.identity else None
        if binding:
            self.identity.like_issue = ""
        operation = self.operations[uri] = Mutation(self.session.generation, done)

        def active():
            return self.operations.get(uri) is operation and operation.generation == self.session.generation

        def finish(state, result=None):
            if not active():
                return
            self.operations.pop(uri)
            reading = self.readings.get(uri)
            if reading is not None and result is not None:
                self._observe(reading, result)
            if binding and binding == self.identity():
                if state == "unconfirmed":
                    self.identity.like_issue = "Curtida · A consulta após o envio não confirmou a alteração."
                elif state == "cancelled":
                    self.identity.like_issue = "Curtida · Comando cancelado na revalidação antes do envio."
            self._schedule()
            done(state)
            self.on_change()

        def checked(result):
            if not active():
                return
            if result.error:
                finish(library_error(result.error), result)
                return
            if not self.confirmed or not still_current():
                finish("cancelled", result)
                return
            desired = not result.data[0]

            def written(reply):
                if not active():
                    return
                if reply.error == "cancelled":
                    finish("cancelled")
                    self.sync()
                    return
                if reply.error in ("invalid_request", "forbidden", "insufficient_scope",
                                   "rate_limited", "quota_exceeded", "not_found"):
                    finish(library_error(reply.error), reply)
                    return

                def reconciled(observed):
                    if observed.error:
                        finish(library_error(observed.error), observed)
                    elif reply.error or reply.status not in (200, 204) or observed.data[0] != desired:
                        finish("unconfirmed", observed)
                    else:
                        finish("on" if desired else "off", observed)

                self._contains(uri, reconciled)

            def dispatch(live, _state=None, error=""):
                if not active():
                    return
                if not live or not self.confirmed or not still_current():
                    finish("cancelled" if error in ("", "local") else library_error(error))
                    return
                self.api.request("PUT" if desired else "DELETE", "/me/library", written,
                                 query={"uris": uri}, scopes=TOGGLE,
                                 before_send=lambda: live() and active() and self.confirmed and still_current())

            if self.identity:
                if not binding or (binding.owner, binding.track) != target:
                    finish("cancelled")
                    return
                self.identity.verify(binding, Gio.Cancellable(), dispatch)
            else:
                dispatch(lambda: True)

        self.on_change()
        # A leitura em curso, se houver, é deduplicada pelo cliente compartilhado.
        self._contains(uri, checked)

    def invalidate(self):
        operations, self.operations = self.operations, {}
        if self.account_retry is not None:
            self.account_retry()
            self.account_retry = None
        if self.account_request is not None:
            self.account_request.cancel()
            self.account_request = None
        self.account, self.confirmed, self.account_due, self.account_error = None, False, 0, ""
        for uri in tuple(self.readings):
            self._drop(uri)
        for _, uri in self.targets:
            self.readings[uri] = Reading()
        for operation in operations.values():
            operation.done("cancelled")
        self._schedule()
        self.on_change()

    def close(self):
        self.targets.clear()
        self.invalidate()
