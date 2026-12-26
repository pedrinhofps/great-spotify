"""Vínculo Connect confirmado pelo usuário, com evidência efêmera por sessão GSMTC."""
import asyncio
from dataclasses import dataclass, replace
from hashlib import sha256
import secrets
import socket
import time
from unicodedata import normalize

from gi.repository import Gio

from . import storage
from .mpris_state import Playback, SPOTIFY, Track
from .spotify_credentials import SCOPES
from .spotify_library import LABELS, TOGGLE
from .spotify_playlists import READ_PLAYER, parse_device, parse_state

POLL = 15
VALID = 22
WRITE_WINDOW = 3
DURATION_TOLERANCE_MS = 1000

OPERATIONS = {
    "/me": "Perfil",
    "/me/player/devices": "Dispositivos",
    "/me/player": "Reprodução",
    "/me/library/contains": "Consulta de curtida",
    "/me/library": "Alteração de curtida",
    "/me/playlists": "Minhas playlists",
    "/me/player/play": "Iniciar reprodução",
}


@dataclass(frozen=True)
class LocalBinding:
    """Evidência autenticada da 8F, jamais construída com ajustes do host."""
    account: str
    generation: int
    owner: str
    media_generation: int
    device: tuple[str, str, str]
    track: str
    local_track: Track


def _candidate(listing, hostname):
    rows = listing.get("devices") if isinstance(listing, dict) else None
    if not isinstance(rows, list) or not 1 <= len(rows) <= 50:
        return None, "Lista de dispositivos indisponível."
    devices = []
    for row in rows:
        if not isinstance(row, dict) or type(row.get("is_active")) is not bool:
            return None, "Estado de dispositivo inválido."
        # A API permite id nulo. Só ignorar outro dispositivo comprovadamente
        # inativo, sem omitir um homônimo, um possível ativo ou um ID repetido.
        name = row.get("name")
        if (row.get("id", "") is None and not row["is_active"] and isinstance(name, str)
                and name.isprintable() and name.strip() and len(name) <= 100
                and name.strip().casefold() != hostname.casefold()):
            continue
        device = parse_device(row)
        if not device:
            return None, "Dispositivo sem identificador válido."
        devices.append(device)
    if len({d.identity for d in devices}) != len(devices) or sum(d.active for d in devices) != 1:
        return None, "O Spotify não indicou um único dispositivo ativo."
    local = [i for i, d in enumerate(devices) if d.name.casefold() == hostname.casefold()]
    if len(local) != 1:
        return None, "O nome deste computador está ausente ou repetido no Spotify."
    device = devices[local[0]]
    if not device.local_candidate:
        return None, "Selecione este computador no Spotify e desative a sessão privada."
    return device, ""


def candidate(listing, hostname):
    return _candidate(listing, hostname)[0]


def _same_text(value, expected):
    # GSMTC já remove espaços externos. Manter maiúsculas e acentos.
    return (bool(expected) and isinstance(value, str)
            and normalize("NFC", value.strip()) == normalize("NFC", expected))


def _same_artists(artists, expected):
    # Conferir a lista completa na ordem da API, sem dividir nomes com pontuação.
    if not isinstance(artists, list) or not artists:
        return False
    names = [a.get("name") if isinstance(a, dict) else None for a in artists]
    if not all(isinstance(name, str) and name.strip() for name in names):
        return False
    return any(_same_text(separator.join(names), expected)
               for separator in (", ", "; ", " & ", " • ", ",", ";"))


def _matches(raw, media, device, *, offset):
    """A URI vem exclusivamente de item. Os textos só podem vetar a operação."""
    state = parse_state(raw)
    local = media.state
    track = local.track
    pos = media.position_us()
    if not state or not isinstance(raw.get("item"), dict):
        return None, "Reprodução · O Spotify não informou o item atual."
    item = raw["item"]
    if raw.get("currently_playing_type") != "track" or item.get("type") != "track":
        return None, "Reprodução · O item atual não é uma música."
    if item.get("is_local") is True:
        return None, "Reprodução · Arquivo local sem suporte a curtidas."
    if item.get("is_playable") is False or item.get("restrictions"):
        return None, "Reprodução · Música indisponível ou restrita."
    if not state.track or item.get("id") != state.track.split(":")[-1] or item.get("is_local") is not False:
        return None, "Reprodução · Não foi possível confirmar a URI, o ID e a origem da música."
    if state.device != device or not device.local_candidate:
        return None, "O dispositivo da reprodução diverge da lista do Spotify."
    if state.playing is not (local.playback is Playback.PLAYING):
        return None, "O estado de reprodução diverge do Windows."
    if pos is None or state.position is None or abs(pos // 1000 - state.position) > 2000:
        return None, "A posição da música está ausente ou diverge do Windows."
    duration = item.get("duration_ms")
    if not _same_text(item.get("name"), track.title):
        return None, "O título da música diverge do Windows."
    if not _same_artists(item.get("artists"), track.artist):
        return None, "Os artistas da música divergem do Windows."
    if not track.duration_us or type(duration) is not int or duration <= 0 or state.position > duration:
        return None, "Duração ou posição da música inválida."
    difference = abs(duration - track.duration_us // 1000)
    if difference > DURATION_TOLERANCE_MS:
        # O Desktop pode descontar 5 s com arredondamento de 1 ms.
        # Toda exceção exige uma segunda amostra em _probe.
        if not offset or abs(difference - 5000) > 1:
            return None, "A duração diverge do Windows. Aguarde a sincronização da música."
        if not track.album:
            return None, "O Windows não informou o álbum para conferir a diferença de duração."
        if abs(pos // 1000 - state.position) > (500 if state.playing else 1):
            return None, "A posição diverge do Windows na conferência da duração."
    if track.album and (not isinstance(item.get("album"), dict)
                        or not _same_text(item["album"].get("name"), track.album)):
        return None, "O álbum diverge do Windows."
    return state, ""


def matches(raw, media, device, *, offset=False):
    return _matches(raw, media, device, offset=offset)[0]


class LocalIdentity:
    def __init__(self, api, media, library, *, hostname=None, clock=time.monotonic):
        self.api, self.media, self.library = api, media, library
        self.session = api.session
        self.hostname = hostname or socket.gethostname()
        self.clock = clock
        self.key = self.binding = self.offer = self.pending = self.timer = None
        self.state = None
        self.expires = 0
        self.ticket = ""
        self.error = ""
        self.listeners = set()
        self.demand = False
        self.revision = 0
        self.resolving = False
        self.retry_at = None
        self.like_issue = ""
        self.alignment = self.followup = None
        self.last_issue = None
        self.last_write = ""

    def observe_result(self, method, path, status, error):
        # Apenas categorias fixas. Não reter URLs, parâmetros, corpos ou dados da conta.
        if error in ("stale", "cancelled"):
            return
        label = OPERATIONS.get(path, "Catálogo")
        origin = f"HTTP {status}" if type(status) is int and 100 <= status <= 599 else "sem resposta HTTP"
        if path == "/me/library":
            label = "Descurtir" if method == "DELETE" else "Curtir"
            # A releitura da biblioteca não apaga o resultado do envio.
            if (binding := self()) and self.library.busy((binding.owner, binding.track)):
                self.last_write = f"{label} · {origin}"
        if error:
            reason = {"network": "falha de rede", "timeout": "tempo esgotado",
                      "quota_exceeded": "cota esgotada", "rate_limited": "limite de solicitações",
                      "premium": "Premium necessário", "forbidden": "acesso negado",
                      "unauthorized": "sem autorização", "insufficient_scope": "permissão ausente",
                      "invalid_response": "resposta inválida"}.get(error, "falha na solicitação")
            issue = (self.session.generation, label, f"{label} · {origin} · {reason}.")
        elif self.last_issue and (self.last_issue[1] == label or
                                  path == "/me/library" and self.last_issue[1] in ("Curtir", "Descurtir")):
            issue = None
        else:
            return
        if self.last_issue != issue:
            self.last_issue = issue
            self._notify()

    def diagnostic(self, *, library_scopes=None):
        tokens = self.session.tokens
        if not tokens:
            return ""
        issue = self.like_issue if library_scopes else ""
        if (self.last_issue and self.last_issue[0] == self.session.generation
                and (not library_scopes or self.last_issue[1] not in ("Catálogo", "Minhas playlists", "Iniciar reprodução"))):
            issue = self.last_issue[2]
        scopes = READ_PLAYER | library_scopes if library_scopes else SCOPES
        missing = scopes - tokens.scopes
        if missing:
            return issue or "Atualize a autorização. Faltam " + ", ".join(sorted(missing)) + "."
        if library_scopes != TOGGLE:
            return issue
        target = self.target(self.media.state)
        track = "Faixa confirmada" if target else "Faixa não confirmada"
        permission = "Escrita permitida no plugin" if self.library.confirmed else "Escrita não confirmada"
        state = LABELS[self.library.state_for(target)] if target in self.library.targets else "Sem consulta"
        summary = f"{track} · {permission} · {state}"
        if self.last_write and not issue.startswith(self.last_write):
            last = " · Último envio · " + self.last_write
            # O inspector limita o diagnóstico a 200 caracteres. Priorizar o bloqueio.
            if len(summary + last + ". " + issue) <= 200:
                summary += last
        elif not self.last_write and not issue:
            summary += " · Sem envio"
        return summary + ". " + issue if issue else summary + "."

    def _source(self):
        account = self.library.account
        state = self.media.state
        tokens = self.session.tokens
        if (self.demand and tokens and READ_PLAYER <= tokens.scopes and account and self.media.available
                and state.player == SPOTIFY and state.playback in (Playback.PLAYING, Playback.PAUSED)
                and (owner := self.media.owner_for(state)) and state.track.duration_us):
            # Uma nova referência COM de miniatura não troca a faixa.
            return (account["id"], self.session.generation, owner, self.media.target_generation,
                    replace(state.track, art_url=""), state.playback)

    def __call__(self):
        if self.binding and self.clock() < self.expires and self.key == self._source():
            return self.binding

    def target(self, state):
        binding = self()
        if binding and state is self.media.state and self.media.owner_for(state) == binding.owner:
            return binding.owner, binding.track

    def local(self):
        if (b := self()) and (pos := self.media.position_us()) is not None:
            return b.owner, b.track, self.media.state.playback is Playback.PLAYING, pos // 1000

    def _marker(self, binding):
        key = self.session.config.client_id + "/" + binding.account
        name = "computer-" + sha256(key.encode()).hexdigest()
        signature = sha256("\0".join(binding.device).encode()).digest()
        return self.session.file.path.parent / name, signature

    def _known(self, binding):
        path, expected = self._marker(binding)
        try:
            with storage.read_binary(path) as stream:
                return stream.read(33) == expected
        except OSError:
            return False

    def status(self):
        b = self()
        if b:
            return {"message": "Computador vinculado · " + b.device[1], "bound": True}
        if self.offer and self.key == self._source() and self.clock() < self.expires:
            return {"name": self.offer.device[1], "ticket": self.ticket}
        if self.error:
            return {"message": self.error}
        if self.session.tokens and not READ_PLAYER <= self.session.tokens.scopes:
            return {"message": "Sem permissão de leitura da reprodução para vincular este computador."}
        if not self.media.available:
            return {"message": "O Windows não identificou uma única sessão do Spotify Desktop."}
        if not self._source():
            return {"message": "O Windows não informou uma música com duração. Reproduza uma no Spotify Desktop."}
        return {"message": "Conferindo o dispositivo e a música no Spotify…"}

    def confirm(self, ticket, generation):
        if (not self.offer or not ticket or ticket != self.ticket or type(generation) is not int
                or self.clock() >= self.expires
                or self.key != self._source() or generation != self.session.generation):
            return False
        path, signature = self._marker(self.offer)
        try:
            storage.atomic_bytes(path, signature)
        except OSError:
            self.error = "Não foi possível salvar o vínculo."
            self.offer = None
            self._notify()
            return False
        self.sync(True, force=True)
        return True

    def _notify(self):
        for callback in tuple(self.listeners):
            callback()

    def sync(self, demand, *, force=False):
        self.demand = demand
        if demand:
            self.library.request_account()
        source = self._source()
        if self.key == source and not force:
            return
        self.revision += 1
        self.alignment = None
        if self.followup:
            self.followup.cancel()
            self.followup = None
        self.key = source
        self.resolving = bool(source)
        self.retry_at = None
        self.like_issue = ""
        self.last_write = ""
        if self.pending:
            self.pending.cancel()
        if self.timer:
            self.timer.cancel()
        self.pending = self.timer = self.binding = self.offer = self.state = None
        self.error = self.ticket = ""
        if source:
            self.timer = asyncio.get_running_loop().call_later(.15, self._refresh)
        self._notify()

    def request_like_target(self):
        # Depois das duas leituras desencontradas, o Connect pode alcançar o
        # Windows antes da próxima consulta periódica. Só reabrir no toque,
        # com intervalo e sem antecipar tentativas após erros HTTP.
        if (self.retry_at is not None and self.clock() >= self.retry_at and not self.pending
                and self.key and self.key == self._source()):
            self.timer.cancel()
            self.retry_at = None
            self.resolving = True
            self.timer = asyncio.get_running_loop().call_soon(self._refresh, False)
        return self.resolving

    def _refresh(self, retry=True):
        self.timer = None
        if not self.key or self.key != self._source():
            self.sync(self.demand)
            return
        cancel = self.pending = Gio.Cancellable()
        self.retry_at = None

        def received(binding, state, error, detail):
            if self.pending is not cancel:
                return
            self.pending = None
            self.expires = self.clock() + VALID
            if binding != self.binding:
                self.like_issue = ""
                self.last_write = ""
            self.offer = self.binding = None
            self.error = {"network": "Sem conexão com a internet.", "timeout": "O Spotify demorou a responder.",
                          "forbidden": "O Spotify recusou o acesso.", "premium": "Spotify Premium necessário.",
                          "rate_limited": "Limite de solicitações do Spotify."}.get(error, detail)
            if binding:
                if self._known(binding):
                    self.binding = binding
                else:
                    self.offer = binding
                    self.ticket = secrets.token_hex(16)
            self.state = state
            # A troca de faixa no GSMTC pode anteceder a atualização do Connect.
            # Uma única nova leitura, sem repetir mutações nem contornar o Retry-After.
            self.resolving = retry and not binding and error == "local"
            if self.resolving:
                self.timer = asyncio.get_running_loop().call_later(2, self._refresh, False)
            else:
                if error == "local":
                    self.retry_at = self.clock() + 2
                self.timer = asyncio.get_running_loop().call_later(POLL if binding else 30, self._refresh)
            self._notify()

        self._probe(cancel, received)

    def _probe(self, cancel, done, *, writing=False):
        source, revision = self.key, self.revision
        started = self.clock()
        group = object() if writing else None

        def valid():
            return (source and self._source() == source and revision == self.revision
                    and not cancel.is_cancelled() and self.clock() - started < (WRITE_WINDOW if writing else 7))

        def fail(error, detail="Tempo de sincronização esgotado ou faixa alterada no Windows."):
            done(None, None, error or "local", detail)

        def listed(result):
            if result.error or not valid():
                fail(result.error)
                return
            device, detail = _candidate(result.data, self.hostname)
            if not device:
                fail("local", detail)
                return

            def observed(reply, previous=None):
                if reply.error or not valid():
                    fail(reply.error)
                    return
                state, detail = _matches(reply.data, self.media, device, offset=True)
                if not state:
                    fail("local", detail)
                    return
                binding = LocalBinding(*source[:4], device.signature, state.track, source[4])
                duration = reply.data["item"]["duration_ms"]
                drift = duration - source[4].duration_us // 1000
                if abs(drift) > DURATION_TOLERANCE_MS:
                    pos, now = self.media.position_us() // 1000, self.clock()
                    # Em pausa, as duas posições precisam permanecer idênticas
                    # às da primeira amostra, inclusive na verificação do toque.
                    alignment = binding, drift, None if state.playing else (pos, state.position)
                    if writing:
                        if self.alignment != alignment or now >= self.expires:
                            fail("local", "Revalidação · A duração ou posição mudou ou a confirmação expirou.")
                            return
                    elif previous is None:
                        def again():
                            self.followup = None
                            if valid():
                                self.api.request("GET", "/me/player", lambda r: observed(r, sample),
                                                 scopes=READ_PLAYER, cancel=cancel, group=object())
                            else:
                                fail("local")
                        sample = alignment, pos, state.position, now
                        self.followup = asyncio.get_running_loop().call_later(1.25, again)
                        return
                    else:
                        first, local_pos, remote_pos, start = previous
                        elapsed = (now - start) * 1000
                        if first != alignment or elapsed < 1200:
                            fail("local", "Sincronização · As duas leituras da faixa não coincidiram.")
                            return
                        if state.playing and (abs(pos - local_pos - elapsed) > 400
                                              or abs(state.position - remote_pos - elapsed) > 400):
                            fail("local", "Sincronização · O avanço da faixa nas duas leituras não coincidiu.")
                            return
                        self.alignment = alignment
                elif previous is not None or (writing and self.alignment is not None):
                    fail("local", "Sincronização · A diferença de duração mudou durante a consulta.")
                    return
                elif not writing:
                    self.alignment = None
                done(binding, state, "", "")

            self.api.request("GET", "/me/player", observed, scopes=READ_PLAYER, cancel=cancel, group=group)

        self.api.request("GET", "/me/player/devices", listed, scopes=READ_PLAYER, cancel=cancel, group=group)

    def verify(self, binding, cancel, done):
        deadline = self.clock() + WRITE_WINDOW
        revision = self.revision

        def live():
            return bool(binding and binding == self() and self.revision == revision
                        and not cancel.is_cancelled() and self.clock() < deadline)

        def received(current, state, error, detail):
            if current != binding or not live():
                # Uma troca no Connect pode não gerar evento GSMTC. Derrubar também
                # as guardas dos outros consumidores que ainda aguardam o envio.
                if live() and current != binding and error in ("", "local", "not_found"):
                    self.sync(self.demand, force=True)
                    self.error = detail or "O computador ou a música mudou. Comando bloqueado."
                done(None, None, error or "local")
            else:
                self.expires = self.clock() + VALID
                done(live, state, "")

        if live():
            self._probe(cancel, received, writing=True)
        else:
            done(None, None, "local")

    def close(self):
        self.listeners.clear()
        self.sync(False)
