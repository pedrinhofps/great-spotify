"""Reprodução de contextos no Spotify local ou em um destino Connect confirmado."""

from dataclasses import dataclass, replace
import re
import socket
import time

from gi.repository import Gio, GLib

from .appearance import plain_text
from .spotify_catalog import ITEM_PAGE, PRIVATE, SpotifyCatalog, nonnegative, typed_uri
from .spotify_models import HttpResult
from .spotify_library import ACCOUNT_ID, track_uri
from .mpris_state import Playback, SPOTIFY

READ_PLAYER = frozenset({"user-read-playback-state"})
PLAY = READ_PLAYER | {"user-modify-playback-state"}
POLL = 15
METADATA = 300
DEVICE_ID = re.compile(r"[A-Za-z0-9_-]{1,128}")
AUTH = {"unauthorized", "insufficient_scope", "denied", "expired", "revoked"}
LABELS = {
    "unconfigured": "Selecione um conteúdo",
    "destination": "Confirme o dispositivo ativo no inspector",
    "unknown": "Estado desconhecido",
    "active": "Em reprodução",
    "paused": "Em pausa",
    "inactive": "Inativo",
    "working": "Comando em andamento…",
    "unavailable": "Dispositivo indisponível",
    "restricted": "Dispositivo restrito ou em sessão privada",
    "context_unavailable": "Conteúdo indisponível",
    "unsupported": "Modo de início indisponível para este contexto",
    "empty": "Contexto vazio",
    "removed": "Faixa ausente, indisponível ou com ocorrência incerta",
    "no_memory": "Sem posição memorizada",
    "fallback": "Sem posição memorizada. Foi solicitado o início do contexto.",
    "fallback_removed": "Faixa memorizada indisponível. Foi solicitado o início do contexto.",
    "unauthorized": "Conecte a conta Spotify",
    "insufficient_scope": "Autorize a reprodução Spotify",
    "denied": "Autorização recusada",
    "revoked": "Sessão revogada ou inválida",
    "expired": "Autorização expirada",
    "premium": "Spotify Premium necessário",
    "forbidden": "Acesso recusado pelo Spotify",
    "vault_failed": "Aguardando a carteira do sistema",
    "loading": "Recuperando a conta Spotify…",
    "local": "Abra o Spotify neste computador e selecione-o como dispositivo ativo.",
    "auto": "Spotify local automático",
    "network": "Rede indisponível para acessar o Spotify",
    "timeout": "Tempo de resposta do Spotify esgotado",
    "service": "Serviço do Spotify indisponível",
    "invalid_response": "Resposta inválida do Spotify",
    "connection": "Falha de conexão ou resposta da API",
    "rate_limited": "Limite de solicitações Spotify",
    "quota_exceeded": "Cota da API esgotada",
    "unconfirmed": "Comando sem confirmação",
    "started": "Reprodução confirmada",
    "context_started": "Contexto confirmado. A primeira faixa não pôde ser verificada.",
    "partial": "Reprodução confirmada. Ajustes incompletos:",
    "busy": "Outra operação de reprodução está em andamento",
}


def error_state(error):
    return {
        "premium": "premium", "not_found": "context_unavailable", "forbidden": "forbidden", "unauthorized": "unauthorized",
        "insufficient_scope": "insufficient_scope", "rate_limited": "rate_limited", "quota_exceeded": "quota_exceeded",
        "local": "local", "network": "network", "timeout": "timeout", "unavailable": "service", "invalid_response": "invalid_response",
        "cancelled": "unknown", "stale": "unknown", "busy": "busy", "expired": "expired",
    }.get(error, "connection")


@dataclass(frozen=True)
class Device:
    identity: str
    name: str
    kind: str
    active: bool
    restricted: bool
    private: bool
    volume: bool

    @property
    def eligible(self):
        return self.active and not (self.restricted or self.private)

    @property
    def local_candidate(self):
        return self.kind.casefold() == "computer" and bool(self.name) and self.eligible

    @property
    def signature(self):
        return self.identity, self.name, self.kind

    def public(self):
        return {"name": self.name, "type": self.kind, "active": self.active,
                "restricted": self.restricted or self.private, "volume": self.volume, "eligible": self.local_candidate}


def parse_device(raw):
    if not isinstance(raw, dict):
        return None
    identity = raw.get("id")
    if not isinstance(identity, str) or not DEVICE_ID.fullmatch(identity):
        return None
    return Device(identity, plain_text(raw.get("name"), 100), plain_text(raw.get("type"), 40),
                  raw.get("is_active") is True, raw.get("is_restricted") is not False,
                  raw.get("is_private_session") is not False, raw.get("supports_volume") is True)


@dataclass(frozen=True)
class PlaybackState:
    device: Device | None
    context: str | None
    track: str
    original: str
    playing: bool | None
    position: int | None
    timestamp: int | None
    shuffle: bool | None
    repeat: str
    volume: int | None

    def matches(self, uri):
        if typed_uri(uri, "track"):
            if self.context is None:
                return None
            if self.track or self.original:
                return self.context in ("", uri) and uri in (self.track, self.original)
            return None
        return self.context == uri if self.context is not None else None


def parse_state(raw):
    if not isinstance(raw, dict):
        return None
    item, context, device = (raw.get(key) for key in ("item", "context", "device"))
    track = typed_uri(item.get("uri"), "track") if isinstance(item, dict) else ""
    linked = item.get("linked_from") if isinstance(item, dict) else None
    original = typed_uri(linked.get("uri"), "track") if isinstance(linked, dict) else ""
    if context is None and "context" in raw:
        uri = ""
    elif isinstance(context, dict) and isinstance(context.get("uri"), str) and context["uri"].startswith("spotify:"):
        uri = context["uri"]
    else:
        uri = None
    playing, shuffle = raw.get("is_playing"), raw.get("shuffle_state")
    timestamp = raw.get("timestamp")
    return PlaybackState(parse_device(device), uri, track, original, playing if type(playing) is bool else None,
                         nonnegative(raw.get("progress_ms")), timestamp if type(timestamp) is int else None,
                         shuffle if type(shuffle) is bool else None, raw.get("repeat_state"),
                         nonnegative(device.get("volume_percent")) if isinstance(device, dict) else None)


@dataclass
class Metadata:
    cover: bool
    count: bool
    due: float = 0
    value: object = None
    error: str = ""
    cancel: Gio.Cancellable | None = None


def after_ms(delay, callback):
    def fire():
        callback()
        return GLib.SOURCE_REMOVE

    source = GLib.timeout_add(delay, fire)
    return lambda: GLib.source_remove(source)


def local_playback(media):
    state = media.state
    if state.player != SPOTIFY:
        return None
    owner = media.owner_for(state)
    uri = track_uri(state)
    position = media.position_us()
    if not owner or not uri or position is None:
        return None
    return owner, uri, state.playback is Playback.PLAYING, position // 1000


class SpotifyPlaylists:
    def __init__(self, api, session, memory, *, clock=time.monotonic, later=after_ms, local=None):
        self.api, self.session, self.memory = api, session, memory
        self.local = local
        self.identity = None
        self.automatic = {}
        self.catalog = SpotifyCatalog(api)
        self.clock, self.later = clock, later
        self.on_change = lambda: None
        self.targets = {}
        self.counts = frozenset()
        self.metadata = {}
        self.confirmed = {}
        self.offers = {}
        self.serial = 0
        self.generation = session.generation
        self.state = None
        self.state_error = ""
        self.due = 0
        self.poll = None
        self.timer = None
        self.operation = None
        self.account = None
        self.working_context = None

    def permission(self, scopes):
        tokens = self.session.tokens
        if tokens is None:
            return {"expired": "expired", "unauthorized": "revoked", "denied": "denied",
                    "vault_failed": "vault_failed", "loading": "loading"}.get(
                self.session.state, "unauthorized")
        return "" if scopes <= tokens.scopes else "insufficient_scope"

    def sync_session(self):
        if self.generation != self.session.generation:
            self.generation = self.session.generation
            self.reset()
            if self.session.tokens is None:
                self.memory.clear()
        self.sync()

    def reset(self):
        self.account, self.state, self.state_error, self.due = None, None, "", 0
        self.confirmed.clear()
        self.automatic.clear()
        self.offers.clear()
        self.memory.unbind()
        for entry in self.metadata.values():
            if entry.cancel:
                entry.cancel.cancel()
        self.metadata.clear()
        if self.poll:
            self.poll.cancel()
            self.poll = None
        if self.timer:
            self.timer()
            self.timer = None
        if self.operation:
            self.operation.cancel()
            self.operation = None

    def _on_timer(self):
        self.timer = None
        self.sync()

    def _read_state(self, callback, cancel):
        def received(result):
            if result.error:
                callback(result)
            elif result.status == 204:
                callback(HttpResult(data=None, status=204))
            elif (state := parse_state(result.data)) is not None:
                callback(HttpResult(data=state))
            else:
                callback(HttpResult(error="invalid_response"))

        self.api.request("GET", "/me/player", received, scopes=READ_PLAYER, cancel=cancel)

    def _devices(self, callback, cancel, *, automatic=False):
        def received(result):
            if result.error:
                callback(result)
                return
            values = result.data.get("devices") if isinstance(result.data, dict) else None
            if not isinstance(values, list) or len(values) > 50:
                callback(HttpResult(error="invalid_response"))
                return
            devices = tuple(device for raw in values if (device := parse_device(raw)))
            if automatic and len(devices) != len(values):
                callback(HttpResult(error="local"))
                return
            if len({device.identity for device in devices}) != len(devices):
                callback(HttpResult(error="invalid_response"))
                return
            callback(HttpResult(data=devices))

        self.api.request("GET", "/me/player/devices", received, scopes=READ_PLAYER, cancel=cancel)

    def _profile(self, callback, cancel):
        def received(result):
            if result.error:
                callback(result)
                return
            data = result.data
            account = data.get("account_id") if isinstance(data, dict) and data.get("type") == "user" else None
            if not isinstance(account, str) or not ACCOUNT_ID.fullmatch(account):
                callback(HttpResult(error="invalid_response"))
                return
            callback(HttpResult(data=(account, plain_text(data.get("display_name"), 80))))

        self.api.request("GET", "/me", received, cancel=cancel)

    def offer(self, context, callback, cancel):
        self.offers.pop(context, None)
        self.serial += 1
        ticket = self.serial

        def account(result):
            if result.error:
                callback(result)
                return
            if self.account is not None and self.account[0] != result.data[0]:
                self.reset()
                self.memory.clear()
            self.account = result.data

            def devices(found):
                if found.error:
                    callback(found)
                    return
                self.offers[context] = (ticket, self.clock() + 60, found.data, result.data[0])
                callback(HttpResult(data={"ticket": ticket, "account": result.data[1],
                                          "devices": [value.public() for value in found.data]}))

            self._devices(devices, cancel)

        self._profile(account, cancel)

    def confirm(self, context, ticket, index):
        offer = self.offers.get(context)
        if (offer is None or type(ticket) is not int or type(index) is not int or ticket != offer[0]
                or self.clock() > offer[1] or not 0 <= index < len(offer[2])
                or self.account is None or offer[3] != self.account[0]):
            return False
        device = offer[2][index]
        if not device.local_candidate or self.permission(PLAY):
            return False
        self.offers.pop(context)
        self.confirmed[context] = (self.account[0], device)
        self.due = 0
        self.sync()
        self.on_change()
        return True

    def destination(self, context):
        if auth := self.permission(PLAY):
            return {"state": auth}
        target = self.confirmed.get(context)
        if target is None:
            return {"state": "destination"}
        return {"state": "confirmed", "name": target[1].name}

    def forget(self, context):
        self.offers.pop(context, None)
        self.confirmed.pop(context, None)
        self.automatic.pop(context, None)
        self.sync()

    def set_targets(self, targets, counts=frozenset()):
        if targets != self.targets or counts != self.counts:
            self.targets, self.counts = targets, counts
            self.sync()

    def sync(self):
        if self.timer:
            self.timer()
            self.timer = None
        wanted = {}
        for options, cover in self.targets.values():
            if options.uri:
                wanted[options.uri] = wanted.get(options.uri, False) or cover
        if wanted:
            self.session.initialize()
        authenticated = not self.permission(frozenset())
        for uri, item in tuple(self.metadata.items()):
            if not authenticated or wanted.get(uri) != item.cover or item.count != (uri in self.counts):
                del self.metadata[uri]
                if item.cancel:
                    item.cancel.cancel()
        if authenticated:
            for uri, cover in wanted.items():
                self.metadata.setdefault(uri, Metadata(cover, uri in self.counts))
        now = self.clock()
        due = []
        for uri, item in tuple(self.metadata.items()):
            if item.cancel is None and item.due <= now:
                self._metadata(uri, item)
            if item.cancel is None:
                due.append(item.due)
        polling = not self.identity and not self.permission(READ_PLAYER) and any(
            options.uri and context in self._targets_for(options) for context, (options, _) in self.targets.items())
        if polling and self.operation is None:
            if self.poll is None and self.due <= now:
                self._poll()
            if self.poll is None:
                due.append(self.due)
        elif self.poll:
            self.poll.cancel()
            self.poll = None
            self.state = None
        if due:
            delay = min(86400, max(.001, min(due) - now))
            self.timer = self.later(round(delay * 1000), self._on_timer)

    def _metadata(self, uri, item):
        cancel = item.cancel = Gio.Cancellable()

        def received(result):
            if self.metadata.get(uri) is not item:
                return
            item.cancel = None
            item.value, item.error = result.data, error_state(result.error) if result.error else ""
            item.due = self.clock() + max(60 if result.error else METADATA, result.retry_after or 0)
            self.on_change()
            if asynchronous:
                self.sync()

        asynchronous = False
        def detailed(result):
            content = result.data
            if (not item.count or result.error or not typed_uri(uri, "playlist") or self.permission(PRIVATE)
                    or content.total is None or not 0 < content.total <= ITEM_PAGE):
                received(result)
                return

            def counted(reply):
                if not reply.error:
                    received(HttpResult(data=self._with_count(content, reply.data)))
                else:
                    received(result)

            self.catalog.items(uri, counted, cancel, first_only=True)

        self.catalog.details(uri, detailed, cancel, cover=item.cover)
        asynchronous = True

    def _poll(self):
        cancel = self.poll = Gio.Cancellable()

        def received(result):
            if self.poll is not cancel:
                return
            self.poll = None
            self.due = self.clock() + max(POLL if not result.error else 30, result.retry_after or 0)
            self._observe(result)
            if asynchronous:
                self.sync()

        asynchronous = False
        self._read_state(received, cancel)
        asynchronous = True

    def _observe(self, result, *, memorize=True):
        self.state = result.data
        self.state_error = error_state(result.error) if result.error else ""
        if not result.error:
            for targets in (self.confirmed, self.automatic):
                for context, (_, device) in tuple(targets.items()):
                    if self._validate_device(self.state, device):
                        targets.pop(context)
        if memorize and self.state is not None and self.state.device and self.state.device.eligible:
            for context, (options, _) in self.targets.items():
                target = self._targets_for(options).get(context)
                if (target and options.remembers and self.state.matches(options.uri) is True
                        and target[1].signature == self.state.device.signature):
                    self.memory.bind(target[0])
                    self.memory.observe(options.uri, self.state.original or self.state.track, self.state.position)
        self.on_change()

    def count_items(self, uri, result):
        entry = self.metadata.get(uri)
        if entry is None or entry.value is None or not typed_uri(uri, "playlist"):
            return
        entry.value = self._with_count(entry.value, result)
        self.on_change()

    @staticmethod
    def _with_count(content, result):
        items, total, complete = result
        tracks = (sum(item.is_music and bool(item.uri) for item in items)
                  if complete and all(item.is_music is not None for item in items) else None)
        return replace(content, total=total, track_total=tracks)

    def content(self, uri):
        item = self.metadata.get(uri)
        return item.value if item else None

    def _targets_for(self, options):
        return self.automatic if options.device_mode == "auto" else self.confirmed

    def status(self, context, options):
        if not options.uri:
            return "unconfigured"
        if auth := self.permission(PLAY):
            return auth
        target = self._targets_for(options).get(context)
        if self.identity:
            if not self.identity():
                return "local"
            target = (self.identity.binding.account, self.identity.state.device)
        if target is None:
            return "auto" if options.device_mode == "auto" else "destination"
        if self.operation and self.working_context == context:
            return "working"
        # No Windows a leitura periódica pertence ao vínculo compartilhado.
        # Um erro de reconciliação passado não invalida uma leitura nova dele.
        if self.state_error and not self.identity:
            return self.state_error
        state = self.identity.state if self.identity else self.state
        if state is None or state.device is None:
            return "unknown"
        if state.device.signature != target[1].signature:
            return "unavailable"
        if not state.device.eligible:
            return "restricted"
        match = state.matches(options.uri)
        if match is True and state.playing is not None:
            return "active" if state.playing else "paused"
        if self.metadata.get(options.uri) and self.metadata[options.uri].error == "context_unavailable":
            return "context_unavailable"
        return "inactive" if match is False else "unknown"

    def start(self, context, options, current, done):
        self.sync_session()
        if self.identity:
            from .playlist_options import PlaylistOptions
            options = PlaylistOptions(uri=options.uri)
        automatic = options.device_mode == "auto"
        targets = self._targets_for(options)
        target = None if automatic else targets.get(context)
        reason = self.permission(PLAY)
        if not options.uri or reason:
            done(reason or "unconfigured")
            return
        local = self.local() if automatic and self.local else None
        if (automatic and not local) or (not automatic and target is None):
            done("local" if automatic else "destination")
            return
        if self.operation:
            done("busy")
            return

        gate = None
        account, device = target or (None, None)
        cancel = self.operation = Gio.Cancellable()
        self.working_context = context
        generation = self.generation

        def alive():
            return self.operation is cancel and generation == self.session.generation

        def writable():
            if not alive() or not current() or (not automatic and targets.get(context) != target):
                return False
            if self.identity:
                return True  # A reconciliação após play admite a troca da faixa.
            if automatic:
                current_local = self.local()
                return current_local is not None and current_local[0] == local[0]
            return True

        def finish(state, details=()):
            if not alive():
                return
            self.operation = None
            self.working_context = None
            self.due = self.clock() + POLL
            if current():
                done(state, details) if details else done(state)
            self.sync()
            self.on_change()

        def local_matches(state):
            sample = self.local()
            return (state is not None and sample is not None and sample[0] == local[0]
                    and sample[1] in (state.track, state.original) and sample[2] is state.playing
                    and state.position is not None and abs(state.position - sample[3]) <= 3000)

        def checked(result):
            if not writable():
                finish("unknown")
                return
            if result.error:
                finish(error_state(result.error))
                return
            state = result.data
            if automatic and not local_matches(state):
                targets.pop(context, None)
                finish("local")
                return
            issue = self._validate_device(state, device)
            if issue:
                targets.pop(context, None)
                finish(issue)
                return
            if automatic:
                targets[context] = target
            if state.matches(options.uri) is True and options.again == "toggle":
                if state.playing is None:
                    finish("unknown")
                    return
                self._execute(options, device, state, None, not state.playing, writable, finish, cancel)
                return

            uri = options.uri
            content = self.content(uri)
            if self.identity and (content and content.available is False or
                                  self.metadata.get(uri) and self.metadata[uri].error in
                                  ("context_unavailable", "forbidden")):
                finish("context_unavailable")
                return
            if typed_uri(uri, "track"):
                if content and content.available is False:
                    finish("context_unavailable")
                    return
                body = {"uris": [uri]}
            else:
                if content and content.total == 0:
                    finish("empty")
                    return
                body = {"context_uri": uri}
                # Com Shuffle ativo ou desconhecido, solicite explicitamente o primeiro item.
                if self.identity or state.shuffle is not False or state.matches(uri) is True:
                    body["offset"] = {"position": 0}
            self._execute(options, device, state, body, True, writable, finish, cancel, gate=gate)

        def listed(result):
            nonlocal target, device
            if not alive() or not current():
                finish("unknown")
                return
            if result.error:
                finish(error_state(result.error))
                return
            if automatic:
                hostname = socket.gethostname().casefold()
                candidates = [d for d in result.data if d.name.casefold() == hostname]
                if (len(candidates) != 1 or not candidates[0].local_candidate
                        or sum(d.active for d in result.data) != 1):
                    finish("local")
                    return
                device = candidates[0]
                target = (account, device)
            matches = [candidate for candidate in result.data if candidate.signature == device.signature]
            if len(matches) != 1 or not matches[0].active:
                targets.pop(context, None)
                finish("unavailable")
                return
            if not matches[0].eligible:
                targets.pop(context, None)
                finish("restricted")
                return
            self._read_state(checked, cancel)

        self.sync()
        if self.identity:
            binding = self.identity()

            def verified(live, state, _volume, error):
                nonlocal target, device, gate
                if not live:
                    finish(error_state(error))
                    return
                gate = live
                device = state.device
                target = binding.account, device
                checked(HttpResult(data=state))

            self.identity.verify(binding, cancel, verified)
        elif automatic:
            def identified(result):
                nonlocal account
                if not alive() or not current():
                    finish("unknown")
                elif result.error:
                    finish(error_state(result.error))
                else:
                    self.account = result.data
                    account = result.data[0]
                    self._devices(listed, cancel, automatic=True)
            if self.account is None:
                self._profile(identified, cancel)
            else:
                identified(HttpResult(data=self.account))
        else:
            self._devices(listed, cancel)
        self.on_change()

    @staticmethod
    def _validate_device(state, device):
        if state is None or state.device is None or state.device.signature != device.signature:
            return "unavailable"
        return "" if state.device.eligible else "restricted"

    def _execute(self, options, device, before, body, playing, writable, finish, cancel, *, gate=None):
        toggle = body is None
        failures = []
        prefs = []
        if not toggle:
            if options.shuffle != "keep":
                prefs.append(("shuffle", "state", str(options.shuffle == "on").lower(),
                              "Aleatório", lambda state: state.shuffle is (options.shuffle == "on")))
            if options.repeat != "keep":
                prefs.append(("repeat", "state", options.repeat, "Repetição",
                              lambda state: state.repeat == options.repeat))
            if options.volume_mode == "set":
                prefs.append(("volume", "volume_percent", options.volume, "Volume",
                              lambda state: state.volume == options.volume))

        def correct_state(state):
            return (self._validate_device(state, device) == "" and state.playing is playing
                    and state.matches(options.uri) is True)

        def verified(state):
            if not correct_state(state):
                return False
            if toggle:
                return True
            if state.position is None or not 0 <= state.position <= 5000:
                return False
            if before.matches(options.uri) is not True or before.track != state.track or not before.playing:
                return True
            return (before.timestamp != state.timestamp or before.position is not None
                    and state.position + 1000 < before.position)

        def write(path, query, data, verify, complete):
            if not writable():
                finish("unknown")
                return

            def written(reply):
                if not writable():
                    finish("unknown")
                    return

                def read(attempt):
                    if not writable():
                        finish("unknown")
                        return

                    def observed(result):
                        if not writable():
                            finish("unknown")
                            return
                        self._observe(result)
                        state = result.data
                        observed_effect = state is not None and verify(state)
                        acknowledged = not reply.error and reply.status == 204
                        if (acknowledged and not observed_effect and attempt < 2 and not result.error
                                and (state is None or self._validate_device(state, device) == "")):
                            self.later(350 * (attempt + 1), lambda: read(attempt + 1))
                            return
                        complete(acknowledged and observed_effect, state, reply.error or result.error)

                    self._read_state(observed, cancel)

                read(0)

            self.api.request("PUT", "/me/player/" + path, written, scopes=PLAY, cancel=cancel,
                             query={**query, "device_id": device.identity}, body=data,
                             before_send=lambda: writable() and (gate is None or gate()))

        def preference(index, state):
            if not writable():
                finish("unknown")
                return
            if index == len(prefs):
                if state and correct_state(state):
                    failures.extend(pref[3] for pref in prefs if not pref[4](state) and pref[3] not in failures)
                if failures:
                    finish("partial", tuple(failures))
                else:
                    finish("started")
                return
            path, param, value, label, verify = prefs[index]
            if not state or not correct_state(state):
                failures.extend(pref[3] for pref in prefs[index:])
                finish("partial", tuple(failures))
                return
            if path == "volume" and not state.device.volume:
                failures.append(label)
                preference(index + 1, state)
                return
            if verify(state):
                preference(index + 1, state)
                return

            def complete(ok, observed, error):
                if not ok:
                    failures.append(label)
                if not ok and (error != "forbidden" or observed is None):
                    failures.extend(pref[3] for pref in prefs[index + 1:])
                    finish("partial", tuple(failures))
                    return
                preference(index + 1, observed)

            write(path, {param: value}, None, lambda read: correct_state(read) and verify(read), complete)

        def begun(ok, state, error):
            if not ok:
                if error == "not_found":
                    finish("unavailable")
                elif error:
                    finish(error_state(error))
                else:
                    finish("unconfirmed")
                return
            preference(0, state)

        write("play" if playing else "pause", {}, body, verified, begun)
