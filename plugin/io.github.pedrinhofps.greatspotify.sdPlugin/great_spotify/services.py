"""Contratos de mídia e serviços. Nenhuma biblioteca de plataforma na importação."""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
import sys
from typing import Callable, Protocol

from .mpris_state import Loop, MediaState


class CommandResult(str, Enum):
    ACCEPTED = "Comando aceito pelo Spotify."
    CONFIRMED = "Alteração confirmada pelo Spotify."
    UNAVAILABLE = "Spotify indisponível."
    UNSUPPORTED = "O Spotify não oferece este controle no estado atual."
    INVALID = "Valor inválido para o controle solicitado."
    BUSY = "Aguarde a conclusão do comando em andamento."
    STALE = "O Spotify ou a faixa mudou durante o comando."
    DENIED = "O Spotify recusou a alteração por falta de permissão."
    TIMEOUT = "O Spotify não respondeu no tempo esperado."
    FAILED = "Não foi possível executar o comando no Spotify."
    UNCONFIRMED = "O Spotify não confirmou a alteração solicitada."
    UNKNOWN_STATE = "O Spotify não informou um estado válido para este controle."
    QUEUE_FULL = "A fila de controle do Spotify está cheia."
    NO_POSITION = "A posição da faixa está indisponível."
    NO_MEDIA = "O Spotify não informou uma faixa para reiniciar."
    NO_MEMORY = "Nenhum volume anterior foi memorizado para este Spotify."
    RESTORE_OUT_OF_RANGE = "O volume memorizado está fora da faixa de restauração."
    SETTINGS = "A versão da configuração desta ação é incompatível."
    AT_LIMIT = "O volume já está no limite configurado."
    CANCELLED = "A sessão de controle do Spotify foi encerrada."


Completion = Callable[[CommandResult], None]


@dataclass(frozen=True)
class Platform:
    name: str
    media: str | None = None
    volume: str | None = None
    vault: str | None = None
    http: str | None = None
    socket: str | None = None

    def require(self, feature: str) -> str:
        if feature not in ("media", "volume", "vault", "http", "socket"):
            raise ValueError("Serviço desconhecido.")
        provider = getattr(self, feature)
        if not provider:
            raise Unavailable(f"Serviço {feature} indisponível em {self.name}.")
        return provider


class Unavailable(RuntimeError):
    pass


def platform(name: str = sys.platform) -> Platform:
    # Provedores implementados. Disponibilidade real depende da sessão e das DLLs.
    if name == "linux":
        return Platform(name, "mpris", "mpris", "secret-service", "soup", "soup")
    if name == "win32":
        return Platform(name, media="gsmtc", volume="core-audio", socket="websockets")
    raise Unavailable("Sistema operacional sem suporte.")


class Volume(Protocol):
    def set_volume(self, volume: float, done: Completion) -> None: ...


class SessionVolume(Volume, Protocol):
    """Opcional. No mixer, nível e mudo da mesma sessão são independentes."""
    muted: bool | None
    level: float | None
    target_generation: int

    def set_muted(self, muted: bool, done: Completion) -> None: ...
    def subscribe_volume(self, receive: Callable[[], None]) -> Callable[[], None]: ...


class Media(Volume, Protocol):
    state: MediaState
    available: bool
    target_generation: int
    players: frozenset[str]

    def start(self) -> None: ...
    def stop(self) -> None: ...
    def subscribe(self, receive: Callable[[MediaState], None]) -> Callable[[], None]: ...
    def observe_players(self, receive: Callable[[], None]) -> Callable[[], None]: ...
    def display_state(self, mode: str, preferred: str, priority: tuple[str, ...]) -> MediaState: ...
    def owner_for(self, state: MediaState) -> str: ...
    def property_is_recent(self, name: str, seconds: float) -> bool: ...
    def write_is_declared(self, name: str) -> bool: ...
    def reconcile(self, name: str, done: Completion) -> None: ...
    def position_us(self) -> int | None: ...
    def play_pause(self, done: Completion) -> None: ...
    def next(self, done: Completion) -> None: ...
    def previous(self, done: Completion) -> None: ...
    def seek(self, offset_us: int, done: Completion) -> None: ...
    def set_position(self, position_us: int, done: Completion) -> None: ...
    def set_shuffle(self, active: bool, done: Completion) -> None: ...
    def set_loop(self, mode: Loop, done: Completion) -> None: ...


@dataclass(frozen=True)
class ArtworkImage:
    surface: object
    intact: bool = False


class Covers(Protocol):
    on_change: Callable[[], None] | None

    def current(self, url: str | None = None) -> ArtworkImage | None: ...
    def request(self, url: str = "", additional: tuple[str, ...] = ()) -> None: ...


class Vault(Protocol):
    available: bool

    def detect(self, callback: Callable[[bool], None]) -> None: ...
    def perform(self, operation: str, value: str | None, callback: Callable) -> None: ...


class Http(Protocol):
    def request(self, method, url, callback, *, cancel, body=None, form=False, access_token=None): ...


class Session(Protocol):
    def open(self, uuid: str) -> bool: ...
    def receive(self, data: bytes) -> None: ...
    def disconnect(self) -> None: ...
