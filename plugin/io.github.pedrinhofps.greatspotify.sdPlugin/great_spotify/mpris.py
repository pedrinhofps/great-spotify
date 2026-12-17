"""Monitor compartilhado de MPRIS, adaptado do MPRIS Now Playing (MIT)."""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from enum import Enum, auto
from typing import Protocol

from .mpris_state import (
    CONTROL_FLAGS, OPTIONAL_WRITES, PREFIX, PROPERTIES, SPOTIFY, Capabilities,
    Loop, MediaState, Playback, Track, is_spotify, normalize, signed_time,
)

LOG = logging.getLogger(__name__)
RETRY_SECONDS = 5
POSITION_SECONDS = 30
POSITION_TOLERANCE_US = 250_000
# O Spotify pode devolver o volume em passos de 1/65535.
VOLUME_TOLERANCE = 1 / 65535
CONFIRMATION_RECHECK_SECONDS = 1


class Failure(Enum):
    MISSING = auto()
    UNSUPPORTED = auto()
    DENIED = auto()
    TIMEOUT = auto()
    OTHER = auto()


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


@dataclass(frozen=True)
class Interface:
    methods: frozenset[str]
    writable: frozenset[str]


Reply = Callable[[object, Failure | None], None]
Completion = Callable[[CommandResult], None]
Cancel = Callable[[], None]
Schedule = Callable[[int, Callable[[], None]], Cancel]


class Bus(Protocol):
    def start(self, service: MprisService) -> None: ...
    def stop(self) -> None: ...
    def call(self, owner: str, method: str, args: tuple, reply: Reply) -> None: ...


@dataclass
class Player:
    name: str
    owner: str
    props: dict = field(default_factory=dict)
    revisions: dict[str, int] = field(default_factory=dict)
    serial: int = 0
    loaded: bool = False
    interface: Interface | None = None
    rejected: set[str] = field(default_factory=set)
    snapshot: MediaState = MediaState()
    refresh_pending: bool = False
    invalidated: set[str] = field(default_factory=set)
    cancel_refresh: Cancel | None = None
    position_supported: bool = False
    position_pending: bool = False
    position_due: bool = False
    scheduled_position: tuple[int, Cancel] | None = None
    track_generation: int = 0
    observed_at: dict[str, float] = field(default_factory=dict)
    unreadable: set[str] = field(default_factory=set)
    playback_changed_at: float = 0

    @property
    def declared_writes(self) -> frozenset[str]:
        return self.interface.writable.difference(self.rejected, self.unreadable) if self.interface else frozenset()


class MprisService:
    """Um serviço por processo. Chamadas e assinantes usam o mesmo contexto GLib."""

    def __init__(
        self, bus: Bus, schedule: Schedule, clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._bus = bus
        self._schedule = schedule
        self._clock = clock
        self._started = False
        self._online = False
        self._discovered = False
        self._players: set[str] = set()
        self._owner_events: dict[str, str] = {}
        self._selection = 0
        self._target = ""
        self._player: Player | None = None
        self._cancel_discovery: Cancel | None = None
        self._cancel_owner: Cancel | None = None
        self._cancel_confirmation: Cancel | None = None
        self._command: Completion | None = None
        self._subscribers: set[Callable[[MediaState], None]] = set()
        self.state = MediaState()
        self._observed: dict[str, Player] = {}
        self._pending_observers: dict[str, object] = {}
        self._observation: Callable[[], None] | None = None

    @property
    def players(self) -> frozenset[str]:
        return frozenset(self._players)

    def observe_players(self, receive: Callable[[], None]) -> Cancel:
        """Habilita snapshots de outros players enquanto houver uma Wide Key ou prévia atual."""
        self._observation = receive
        self._sync_observers()
        return self._stop_observing

    def _stop_observing(self) -> None:
        self._observation = None
        self._clear_observers()

    def _drop_observer(self, name: str) -> None:
        self._pending_observers.pop(name, None)
        player = self._observed.pop(name, None)
        if player is not None:
            self._cancel_reads(player)

    def _clear_observers(self) -> None:
        for name in self._observed.keys() | self._pending_observers.keys():
            self._drop_observer(name)

    def _sync_observers(self) -> None:
        if self._observation is None or not self._online or not self._discovered:
            return
        # O alvo dos comandos já tem um snapshot. Os demais ficam somente em leitura.
        names = self._players - {self._target}
        current = self._observed.keys() | self._pending_observers.keys()
        for name in current - names:
            self._drop_observer(name)
        for name in sorted(names - current):
            self._observe(name)
        self._observation()

    def _observe(self, name: str) -> None:
        token = self._pending_observers[name] = object()

        def resolved(owner, failure):
            if self._pending_observers.get(name) is not token:
                return
            self._pending_observers.pop(name)
            if failure is None and isinstance(owner, str) and owner.startswith(":"):
                self._observed[name] = player = Player(name, owner)
                self._refresh(player)

        self._bus.call("", "GetNameOwner", (name,), resolved)

    def display_state(self, mode: str, preferred: str, priority: tuple[str, ...]) -> MediaState:
        players = list(self._observed.values())
        if self._player is not None:
            players.append(self._player)

        def matches(name, selector):
            name, selector = name.removeprefix(PREFIX), selector.removeprefix(PREFIX)
            return bool(selector) and (name == selector or name.startswith(selector + "."))

        def rank(player):
            activity = {Playback.PLAYING: 0, Playback.PAUSED: 1, Playback.STOPPED: 2}[player.snapshot.playback]
            order = next((i for i, item in enumerate(priority) if matches(player.name, item)), len(priority))
            if mode == "follow":
                return activity, -player.playback_changed_at, order, player.name
            return order, activity, -player.playback_changed_at, player.name

        choices = (player for player in players
                   if player.loaded and player.snapshot.playback is not Playback.UNAVAILABLE
                   and (mode != "preferred" or matches(player.name, preferred)))
        selected = min(choices, key=rank, default=None)
        if selected is not None:
            return selected.snapshot
        return MediaState(status=("Player MPRIS indisponível." if self._online
                                  else "Barramento D-Bus da sessão indisponível."))

    def owner_for(self, state: MediaState) -> str:
        player = self._player if state.player == self._target else self._observed.get(state.player)
        return player.owner if player is not None and player.loaded and player.snapshot == state else ""

    def _current(self, player: Player) -> bool:
        return player is self._player or self._observed.get(player.name) is player

    def _for_owner(self, owner: str):
        for player in (self._player, *self._observed.values()):
            if player is not None and player.owner == owner and self._current(player):
                yield player

    @staticmethod
    def _cancel_reads(player: Player) -> None:
        if player.cancel_refresh:
            player.cancel_refresh()
        if player.scheduled_position:
            player.scheduled_position[1]()

    def position_us(self) -> int | None:
        return self.state.position_at(self._clock())

    @property
    def target_generation(self) -> int:
        return self._selection

    @property
    def available(self) -> bool:
        return self._player is not None and self._player.loaded

    def property_is_recent(self, name: str, seconds: float) -> bool:
        observed = self._player.observed_at.get(name) if self._player is not None else None
        return observed is not None and self._clock() - observed < seconds

    def write_is_declared(self, name: str) -> bool:
        player = self._player
        return (player is not None and self.state.capabilities.can_control
                and name in player.declared_writes)

    def subscribe(self, receive: Callable[[MediaState], None]) -> Cancel:
        """Recebe mudanças futuras. O estado inicial está em `state`."""
        self._subscribers.add(receive)
        return lambda: self._subscribers.discard(receive)

    def _publish(self, state: MediaState) -> None:
        if state == self.state:
            return
        self.state = state
        for receive in tuple(self._subscribers):
            try:
                receive(state)
            except Exception:
                LOG.warning("Falha ao entregar uma atualização de mídia.")

    def start(self) -> None:
        if not self._started:
            self._started = True
            self._bus.start(self)

    def stop(self) -> None:
        if self._started:
            self._started = False
            self._bus.stop()
            self.bus_lost()

    def bus_ready(self) -> None:
        if not self._started or self._online:
            return
        self._online = True
        self._publish(MediaState(status="Procurando o Spotify no barramento D-Bus."))
        self._discover()

    def bus_lost(self) -> None:
        self._online = self._discovered = False
        self._players.clear()
        self._owner_events.clear()
        if self._cancel_discovery:
            self._cancel_discovery()
            self._cancel_discovery = None
        self._clear_observers()
        self._reset_target("", MediaState())
        if self._observation is not None:
            self._observation()

    def _discover(self) -> None:
        self._cancel_discovery = None
        if not self._online:
            return
        generation = self._selection

        def resolved(names, failure):
            if not self._online or generation != self._selection:
                return
            if failure is not None:
                self._cancel_discovery = self._schedule(RETRY_SECONDS, self._discover)
                return
            self._players = {name for name in names if name.startswith(PREFIX)}
            for name, owner in self._owner_events.items():
                self._remember(name, owner)
            self._owner_events = {name: owner for name, owner in self._owner_events.items()
                                  if owner and is_spotify(name)}
            self._discovered = True
            self._select()
            self._sync_observers()

        self._bus.call("", "ListNames", (), resolved)

    def _remember(self, name: str, owner: str) -> None:
        if owner:
            self._players.add(name)
        else:
            self._players.discard(name)

    def owner_changed(self, name: str, old_owner: str, new_owner: str) -> None:
        if not self._online or not name.startswith(PREFIX):
            return
        known_owner = self._owner_events.get(name)
        if name == self._target and self._player is not None:
            known_owner = self._player.owner
        unchanged = known_owner == new_owner or old_owner == new_owner
        self._remember(name, new_owner)
        if not self._discovered or (new_owner and is_spotify(name)):
            self._owner_events[name] = new_owner
        else:
            self._owner_events.pop(name, None)
        if self._discovered:
            self._select(changed="" if unchanged else name)
            if old_owner != new_owner:
                self._drop_observer(name)
            self._sync_observers()

    def _reset_target(self, name: str, state: MediaState) -> None:
        self._target = name
        self._selection += 1
        if self._cancel_owner:
            self._cancel_owner()
            self._cancel_owner = None
        old, self._player = self._player, None
        if old is not None:
            self._cancel_reads(old)
        if self._cancel_confirmation:
            self._cancel_confirmation()
            self._cancel_confirmation = None
        completion, self._command = self._command, None
        self._publish(state)
        if completion is not None:
            self._deliver(completion, CommandResult.STALE)

    def _select(self, changed: str = "") -> None:
        # Nome canônico primeiro. Instâncias qualificadas têm ordem estável.
        target = SPOTIFY if SPOTIFY in self._players else min(
            (name for name in self._players if is_spotify(name)), default="",
        )
        if target == self._target and target and changed != target:
            return
        if not target:
            state = MediaState(status="Spotify indisponível no barramento D-Bus.")
            if self._target:
                self._reset_target("", state)
            else:
                self._publish(state)
            return
        self._reset_target(target, MediaState(player=target, status="Carregando o estado do Spotify."))
        self._drop_observer(target)
        self._resolve_owner()

    def _resolve_owner(self) -> None:
        self._cancel_owner = None
        target, generation = self._target, self._selection
        if not target:
            return

        def resolved(owner, failure):
            if generation != self._selection:
                return
            if failure is Failure.MISSING:
                self._players.discard(target)
                self._select()
                self._sync_observers()
            elif failure is not None or not isinstance(owner, str) or not owner.startswith(":"):
                self._cancel_owner = self._schedule(RETRY_SECONDS, self._resolve_owner)
                self._publish(MediaState(player=target, status="Não foi possível localizar o Spotify no D-Bus."))
            else:
                self._player = player = Player(target, owner)
                self._refresh(player)

        if owner := self._owner_events.get(target):
            resolved(owner, None)
        else:
            self._bus.call("", "GetNameOwner", (target,), resolved)

    def _introspect(self, player: Player) -> None:
        def introspected(interface, failure):
            if player is self._player and failure is None:
                player.interface = interface
                self._update(player, {})

        self._bus.call(player.owner, "Introspect", (), introspected)

    def _refresh(self, player: Player) -> None:
        player.cancel_refresh = None
        if player.loaded and not player.invalidated:
            self._plan_position(player)
            return
        player.refresh_pending = True
        requested = player.serial

        def loaded(props, failure):
            if not self._current(player):
                return
            player.refresh_pending = False
            if failure is not None:
                if not player.loaded or player.invalidated:
                    self._queue_refresh(player, RETRY_SECONDS)
                if not player.loaded and player is self._player:
                    self._publish(MediaState(
                        player=player.name, status="Não foi possível ler o estado do Spotify.",
                    ))
                self._plan_position(player)
                return
            first_load = not player.loaded
            player.loaded = True
            values = {key: props.get(key) for key in PROPERTIES
                      if player.revisions.get(key, 0) <= requested}
            player.invalidated.difference_update(values)
            if ("Position" not in values and player.snapshot.position_base_us is None
                    and normalize("Position", props.get("Position")) is not None):
                # A resposta estabelece disponibilidade, mas a amostra já ficou antiga.
                player.position_supported = player.position_due = True
            self._update(player, values, tolerance=POSITION_TOLERANCE_US)
            if first_load and player is self._player:
                self._introspect(player)
            if player.invalidated:
                self._queue_refresh(player)

        self._bus.call(player.owner, "GetAll", (), loaded)

    def _queue_refresh(self, player: Player, delay: int = 0) -> None:
        if not self._current(player):
            return
        if not player.refresh_pending and player.cancel_refresh is None:
            player.cancel_refresh = self._schedule(delay, lambda: self._refresh(player))
        self._plan_position(player)

    def properties_changed(self, owner: str, changed: dict, invalidated: tuple[str, ...]) -> None:
        for player in self._for_owner(owner):
            self._apply_properties(player, changed, invalidated)

    def _apply_properties(self, player: Player, changed: dict, invalidated: tuple[str, ...]) -> None:
        values = {key: changed[key] for key in PROPERTIES.intersection(changed)}
        missing = PROPERTIES.intersection(invalidated).difference(values)
        player.invalidated.difference_update(values)
        player.invalidated.update(missing)
        if missing:
            self._queue_refresh(player)
        if values or missing:
            self._update(player, dict.fromkeys(missing) | values, resync=True)

    def seeked(self, owner: str, position: int) -> None:
        if normalize("Position", position) is not None:
            for player in self._for_owner(owner):
                player.invalidated.discard("Position")
                self._update(player, {"Position": position})

    def _capabilities(self, player: Player) -> Capabilities:
        if not player.loaded or player.props.get("CanControl") is not True:
            return Capabilities()
        interface = player.interface
        methods = {
            method for method, flag in CONTROL_FLAGS.items()
            if player.props.get(flag) is True and (interface is None or method in interface.methods)
        }
        if not player.snapshot.track.has_object_path:
            methods.discard("SetPosition")
        writable = frozenset(key for key in player.declared_writes if player.props.get(key) is not None)
        return Capabilities(True, frozenset(methods - player.rejected), writable)

    def _update(self, player: Player, values: dict, *, resync: bool = False, tolerance: int = 0) -> None:
        if values:
            player.serial += 1
            player.revisions.update(dict.fromkeys(values, player.serial))
            normalized = {key: normalize(key, value) for key, value in values.items()}
            player.props.update(normalized)
            player.unreadable.difference_update(key for key, value in normalized.items() if value is not None)

        now = self._clock()
        for name in OPTIONAL_WRITES.keys() & values.keys():
            player.observed_at[name] = now
        before = player.snapshot
        track = player.props.get("Metadata", Track())
        track_changed = before.track.identity != track.identity
        playback = player.props.get("PlaybackStatus", Playback.UNAVAILABLE)
        rate = player.props.get("Rate")
        motion_changed = (before.playback, before.rate) != (playback, rate)
        anchor, position = before.position_anchor, before.position_base_us
        estimated = before.position_at(now)

        if playback is not before.playback:
            player.playback_changed_at = now
        if track_changed:
            player.track_generation += 1
        if track_changed or motion_changed:
            # Uma leitura em andamento pode pertencer à faixa ou ao estado anterior.
            player.serial += 1
            player.revisions["Position"] = player.serial
            anchor, position = now, None if track_changed else estimated

        if "Position" in values:
            sample = player.props["Position"]
            player.position_supported = sample is not None
            bounded = min(sample, track.duration_us) if sample is not None and track.duration_us else sample
            if track_changed or motion_changed or sample is None or estimated is None or abs(bounded - estimated) > tolerance:
                anchor, position = now, bounded
            player.position_due = False
            if sample is not None and player.scheduled_position and player.scheduled_position[0] == POSITION_SECONDS:
                player.scheduled_position[1]()
                player.scheduled_position = None
        elif resync and (track_changed or motion_changed):
            player.position_due = player.position_supported and playback is not Playback.UNAVAILABLE

        status = "" if playback is not Playback.UNAVAILABLE else (
            "O Spotify não informou um estado de reprodução válido." if player.loaded
            else "Carregando o estado do Spotify."
        )
        player.snapshot = MediaState(
            player=player.name, playback=playback, status=status, track=track,
            volume=player.props.get("Volume"), shuffle=player.props.get("Shuffle"),
            loop=player.props.get("LoopStatus"), rate=rate,
            position_base_us=position, position_anchor=anchor if position is not None else 0.0,
        )
        player.snapshot = replace(player.snapshot, capabilities=self._capabilities(player))
        self._plan_position(player)
        if player is self._player:
            self._publish(player.snapshot)
        if self._observation is not None:
            watched = ("playback", "track", "rate", "position_base_us", "position_anchor",
                       "volume", "shuffle", "loop")
            if any(getattr(player.snapshot, key) != getattr(before, key) for key in watched):
                self._observation()

    def _plan_position(self, player: Player) -> None:
        if not self._current(player):
            return
        if (not player.loaded or player.position_pending or player.refresh_pending
                or player.cancel_refresh is not None):
            delay = None
        elif player.position_due and player.snapshot.playback is not Playback.UNAVAILABLE:
            delay = 0
        elif player is self._player and player.position_supported and player.snapshot.playback is Playback.PLAYING:
            delay = POSITION_SECONDS
        else:
            delay = None

        if player.scheduled_position is not None:
            if delay == player.scheduled_position[0]:
                return
            player.scheduled_position[1]()
            player.scheduled_position = None
        if delay is not None:
            player.scheduled_position = delay, self._schedule(delay, lambda: self._read_position(player))

    def _read_position(self, player: Player) -> None:
        player.scheduled_position = None
        player.position_pending, player.position_due = True, False
        revision = player.revisions.get("Position")

        def read(value, failure):
            if not self._current(player):
                return
            player.position_pending = False
            if player.revisions.get("Position") == revision:
                if failure is None:
                    self._update(player, {"Position": value}, tolerance=POSITION_TOLERANCE_US)
                elif failure in (Failure.UNSUPPORTED, Failure.DENIED):
                    self._update(player, {"Position": None})
            self._plan_position(player)

        self._bus.call(player.owner, "Get", ("Position",), read)

    @staticmethod
    def _deliver(completion: Completion, result: CommandResult) -> None:
        try:
            completion(result)
        except Exception:
            LOG.warning("Falha ao entregar o resultado de um comando de mídia.")

    def play_pause(self, done: Completion) -> None:
        if self.state.playback is Playback.UNAVAILABLE:
            self._deliver(done, CommandResult.UNAVAILABLE)
        else:
            self._send("Pause" if self.state.playback is Playback.PLAYING else "Play", (), done)

    def next(self, done: Completion) -> None:
        self._send("Next", (), done)

    def previous(self, done: Completion) -> None:
        self._send("Previous", (), done)

    def seek(self, offset_us: int, done: Completion) -> None:
        if signed_time(offset_us):
            self._send("Seek", (offset_us,), done)
        else:
            self._deliver(done, CommandResult.INVALID)

    def set_position(self, position_us: int, done: Completion) -> None:
        track = self.state.track
        if (normalize("Position", position_us) is None
                or (track.duration_us is not None and position_us > track.duration_us)):
            self._deliver(done, CommandResult.INVALID)
        else:
            self._send("SetPosition", (track.track_id, position_us), done)

    def set_volume(self, volume: float, done: Completion) -> None:
        if type(volume) is int and 0 <= volume <= 1:
            volume = float(volume)
        if normalize("Volume", volume) is None or not 0 <= volume <= 1:
            self._deliver(done, CommandResult.INVALID)
        else:
            self._send("Volume", (volume,), done)

    def set_shuffle(self, active: bool, done: Completion) -> None:
        if type(active) is bool:
            self._send("Shuffle", (active,), done)
        else:
            self._deliver(done, CommandResult.INVALID)

    def set_loop(self, mode: Loop, done: Completion) -> None:
        if isinstance(mode, Loop):
            self._send("LoopStatus", (mode.value,), done)
        else:
            self._deliver(done, CommandResult.INVALID)

    def reconcile(self, name: str, done: Completion) -> None:
        """Atualiza uma propriedade de controle usando o dono e a revisão atuais."""
        if name != "PlaybackStatus" and name not in OPTIONAL_WRITES:
            self._deliver(done, CommandResult.INVALID)
            return
        player = self._player
        if player is None or not player.loaded:
            self._deliver(done, CommandResult.UNAVAILABLE)
            return
        if self._command is not None:
            self._deliver(done, CommandResult.BUSY)
            return
        self._command = done
        revision = player.revisions.get(name)

        def read(value, failure):
            if player is not self._player:
                return
            newer_signal = player.revisions.get(name) != revision
            if failure is None and not newer_signal:
                player.invalidated.discard(name)
                self._update(player, {name: value})
            elif (not newer_signal and name in OPTIONAL_WRITES
                  and failure in (Failure.UNSUPPORTED, Failure.DENIED)):
                player.unreadable.add(name)
                self._update(player, {})
            if player is not self._player:
                return
            self._command = None
            current = player.props.get(name)
            valid = current is not None and current is not Playback.UNAVAILABLE
            if failure is not None and not (newer_signal and valid):
                result = self._failure_result(failure)
            else:
                result = CommandResult.CONFIRMED if valid else CommandResult.UNCONFIRMED
            self._deliver(done, result)

        self._bus.call(player.owner, "Get", (name,), read)

    @staticmethod
    def _failure_result(failure: Failure) -> CommandResult:
        return {
            Failure.MISSING: CommandResult.UNAVAILABLE,
            Failure.UNSUPPORTED: CommandResult.UNSUPPORTED,
            Failure.DENIED: CommandResult.DENIED,
            Failure.TIMEOUT: CommandResult.TIMEOUT,
        }.get(failure, CommandResult.FAILED)

    def _send(self, operation: str, args: tuple, done: Completion) -> None:
        player = self._player
        if player is None or not player.loaded:
            self._deliver(done, CommandResult.UNAVAILABLE)
            return
        if not self.state.capabilities.allows(operation):
            self._deliver(done, CommandResult.UNSUPPORTED)
            return
        if self._command is not None:
            self._deliver(done, CommandResult.BUSY)
            return
        self._command = done
        track_generation = player.track_generation
        signature = OPTIONAL_WRITES.get(operation)
        expected = normalize(operation, args[0]) if signature else None
        before = player.props.get(operation)

        def matches_expected() -> bool:
            actual = player.props.get(operation)
            if operation == "Volume" and expected and actual:
                return abs(actual - expected) <= VOLUME_TOLERANCE
            return actual == expected

        def complete(result: CommandResult) -> None:
            self._command = None
            self._deliver(done, result)

        def read_confirmation(recheck: bool) -> None:
            self._cancel_confirmation = None
            if matches_expected():
                complete(CommandResult.CONFIRMED)
                return
            revision = player.revisions.get(operation)

            def confirmed(value, error):
                if player is not self._player:
                    return
                if error is None and player.revisions.get(operation) == revision:
                    player.invalidated.discard(operation)
                    self._update(player, {operation: value})
                if player is not self._player:
                    return
                if matches_expected():
                    complete(CommandResult.CONFIRMED)
                elif recheck and error is None and player.props.get(operation) == before:
                    # Algumas escritas só se tornam observáveis depois da primeira leitura.
                    self._cancel_confirmation = self._schedule(
                        CONFIRMATION_RECHECK_SECONDS, lambda: read_confirmation(False),
                    )
                else:
                    complete(CommandResult.UNCONFIRMED)

            self._bus.call(player.owner, "Get", (operation,), confirmed)

        def replied(_value, failure):
            if player is not self._player:
                return
            if failure is not None:
                result = self._failure_result(failure)
                if failure in (Failure.UNSUPPORTED, Failure.DENIED):
                    player.rejected.add(operation)
                    self._update(player, {})
                if player is self._player:
                    complete(result)
            elif operation == "SetPosition" and track_generation != player.track_generation:
                complete(CommandResult.STALE)
            elif expected is None:
                complete(CommandResult.ACCEPTED)
            else:
                read_confirmation(True)

        if signature and matches_expected():
            complete(CommandResult.CONFIRMED)
        elif signature:
            self._bus.call(player.owner, "Set", (operation, signature, args[0]), replied)
        else:
            self._bus.call(player.owner, operation, args, replied)
