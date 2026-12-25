"""Ações individuais de reprodução e fila compartilhada do Spotify local."""

import asyncio
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, replace
from decimal import Decimal

from .services import CommandResult, Completion, Media
from .mpris_state import SPOTIFY, MediaState
from .settings import (
    ACTION_PREFIX, MuteOptions, PreviousMode, PreviousOptions, RepeatOptions,
    RestoreMode, Settings, VolumeOptions, volume_method,
)
from .volume_memory import VolumeMemory

MAX_PENDING = 256
PROPERTY_FRESH_SECONDS = 2
VOLUME_ACTIONS = {"volumeup", "volumedown", "mute"}
MODE_PROPERTIES = {"shuffle": "Shuffle", "repeat": "LoopStatus"}
ACTIONS = frozenset({"playpause", "next", "previous", *VOLUME_ACTIONS, *MODE_PROPERTIES})
ACTION_OPTIONS = {
    "previous": PreviousOptions, "mute": MuteOptions, "repeat": RepeatOptions,
    "volumeup": VolumeOptions, "volumedown": VolumeOptions,
}
AMBIGUOUS = {CommandResult.TIMEOUT, CommandResult.UNCONFIRMED, CommandResult.FAILED}
ZERO = Decimal(0)
ONE = Decimal(1)
PERCENT = Decimal("0.01")


@dataclass(frozen=True)
class Intent:
    action: str
    settings: Settings
    target: int
    session: int
    done: Completion
    current: Callable[[], bool]
    provider: object
    ticks: int = 0


class PlaybackControls:
    """Mantém a ordem dos eventos aceitos e resolve cada operação sobre estado recente."""

    def __init__(self, media: Media, memory: VolumeMemory, *, volume=None) -> None:
        self.media = media
        self.memory = memory
        self.volume = volume
        self._scheduled = None
        self._pending: deque[Intent] = deque()
        self._working = False
        self._active_media = None
        self._draining = False
        self._session = 0
        self._unsubscribe = None
        self._target = media.target_generation
        self._observed: float | None = None
        self._remembered: float | None = None
        self._volume_dirty = False
        self._playback_dirty = False
        self._dirty_modes: set[str] = set()

    def open(self) -> None:
        if self._unsubscribe is None:
            self._session += 1
            self._observed = None
            self._volume_dirty = self._playback_dirty = self._working
            self._media_changed(self.media.state)
            if self._working:
                self._dirty_modes.update(MODE_PROPERTIES.values())
            self._unsubscribe = self.media.subscribe(self._media_changed)

    def close(self) -> None:
        if self._unsubscribe is not None:
            self._unsubscribe()
            self._unsubscribe = None
            self._session += 1
        if self._scheduled:
            self._scheduled.cancel()
            self._scheduled = None
        dropped, self._pending = self._pending, deque()
        for intent in dropped:
            intent.done(CommandResult.CANCELLED)

    def _media_changed(self, state: MediaState) -> None:
        target = self.media.target_generation
        if target != self._target:
            self._target = target
            self._observed = self._remembered = None
            self._volume_dirty = self._playback_dirty = False
            self._dirty_modes.clear()
        if state.volume is None:
            return
        previous, self._observed = self._observed, state.volume
        if state.volume == 0 and previous is not None and previous > 0:
            self._remembered = previous
            # O nome qualificado pode conter um identificador efêmero da instância.
            if state.player == SPOTIFY:
                self.memory.write(previous)

    def _provider(self, action, settings):
        if self.volume is None or action not in VOLUME_ACTIONS:
            return self.media
        if hasattr(self.volume, "provider"):
            return self.volume.provider(volume_method(settings))
        return self.volume

    def submit(self, action_id: str, settings: Settings | None, done: Completion, *,
               current: Callable[[], bool] = lambda: True, ticks: int = 0) -> None:
        action = action_id.removeprefix(ACTION_PREFIX)
        if action == action_id or action not in ACTIONS:
            return
        expected = ACTION_OPTIONS.get(action)
        if settings is None or (expected is not None and not isinstance(settings.options, expected)):
            done(CommandResult.SETTINGS)
        elif self._unsubscribe is None:
            done(CommandResult.CANCELLED)
        elif not (provider := self._provider(action, settings)).available:
            done(CommandResult.UNAVAILABLE)
        elif ticks and self._merge_ticks(action, settings, provider, ticks):
            return
        elif len(self._pending) >= MAX_PENDING:
            done(CommandResult.QUEUE_FULL)
        else:
            self._pending.append(Intent(action, settings, provider.target_generation,
                                        self._session, done, current, provider, ticks))
            if self.volume is not None and action in VOLUME_ACTIONS:
                self._defer()
            elif not self._scheduled:
                self._drain()

    def _merge_ticks(self, action, settings, provider, ticks):
        # Apenas giros contíguos da mesma rota. Um resultado por segmento.
        if not self._pending or not isinstance(settings.options, VolumeOptions):
            return False
        last = self._pending[-1]
        if (not last.ticks or last.settings is not settings or last.action != action
                or last.provider is not provider or last.target != provider.target_generation
                or last.session != self._session or not last.current()):
            return False
        self._pending[-1] = replace(last, ticks=last.ticks + ticks)
        return True

    def _defer(self):
        if not self._scheduled and not self._working:
            loop = asyncio.get_running_loop()
            first = self._pending[0]
            provider = self._provider(first.action, first.settings)
            if first.action in VOLUME_ACTIONS and hasattr(provider, "submit_batch"):
                self._scheduled = loop.call_later(provider.batch_delay(), self._drain)
            else:
                self._scheduled = loop.call_soon(self._drain)

    def cancel_obsolete_media(self):
        active = self._active_media
        if active and not active.current():
            self.media.cancel_command()

    def _extend_batch(self, batch, remote):
        first = batch[0]
        while self._pending:
            other = self._pending[0]
            if other.provider is not first.provider:
                break
            if remote:
                if (not isinstance(other.settings.options, VolumeOptions)
                        or other.target != first.target or not other.current()
                        or other.session != first.session):
                    break
            elif not self._compatible(first, first.settings.options, other):
                break
            batch.append(self._pending.popleft())

    def _drain(self) -> None:
        if self._draining:
            return
        self._scheduled = None
        self._draining = True
        try:
            while self._pending and not self._working:
                first = self._pending.popleft()
                if not first.current() or first.provider is not self._provider(first.action, first.settings):
                    first.done(CommandResult.CANCELLED)
                    continue
                batch = [first]
                options = first.settings.options
                provider = self._provider(first.action, first.settings)
                remote = first.action in VOLUME_ACTIONS and hasattr(provider, "submit_batch")
                if isinstance(options, VolumeOptions):
                    self._extend_batch(batch, remote)
                self._active_media = first if first.action not in VOLUME_ACTIONS else None

                self._working = True

                def finish(result, intents=batch):
                    try:
                        for intent in intents:
                            intent.done(result)
                    finally:
                        self._working = False
                        self._active_media = None
                        if self._pending and hasattr(intents[0].provider, "submit_batch"):
                            self._defer()
                        else:
                            self._drain()

                if first.target != provider.target_generation:
                    finish(CommandResult.STALE)
                elif first.action in VOLUME_ACTIONS:
                    if self.volume is None:
                        self._volume(batch, finish)
                    else:
                        def stepped(value, intents=batch):
                            # Durante os GETs ainda não existe um valor de escrita.
                            # Fechar o lote uma única vez, antes de calcular o PUT.
                            if remote and first.ticks:
                                self._extend_batch(intents, True)
                            return self._stepped(value, intents)

                        if remote:
                            def current(intents=batch):
                                return all(i.session == self._session and i.current() for i in intents)

                            provider.submit_batch(first.target, options, stepped, current, finish)
                        else:
                            finish(provider.apply(first.target, options, stepped))
                        if self._pending:
                            self._defer()
                        break
                elif first.action in MODE_PROPERTIES:
                    self._playback_mode(first, finish)
                elif first.action == "previous":
                    self._previous(options, finish)
                elif first.action == "playpause":
                    self._play_pause(first, finish)
                else:
                    self.media.next(finish)
        finally:
            self._draining = False

    @staticmethod
    def _compatible(first: Intent, options: VolumeOptions, following: Intent) -> bool:
        other = following.settings.options
        return (first.action == following.action and first.target == following.target
                and following.current() and first.session == following.session and isinstance(other, VolumeOptions)
                and options.limit == other.limit)

    def _same_session(self, intent: Intent, done: Completion) -> bool:
        if intent.session != self._session or not intent.current():
            done(CommandResult.CANCELLED)
        elif intent.target != self.media.target_generation:
            done(CommandResult.STALE)
        else:
            return True
        return False

    def _play_pause(self, intent: Intent, done: Completion) -> None:
        def toggle(result):
            if not self._same_session(intent, done):
                return
            if result is not CommandResult.CONFIRMED:
                done(result)
                return
            before = self.media.state.playback

            def replied(response):
                if intent.target == self.media.target_generation:
                    self._playback_dirty = response in AMBIGUOUS or (
                        response is CommandResult.ACCEPTED and before is self.media.state.playback
                    )
                done(response)

            self.media.play_pause(replied)

        if self._playback_dirty:
            self.media.reconcile("PlaybackStatus", toggle)
        else:
            toggle(CommandResult.CONFIRMED)

    def _previous(self, options: PreviousOptions, done: Completion) -> None:
        if options.mode is PreviousMode.PREVIOUS:
            self.media.previous(done)
            return
        position = self.media.position_us()
        if options.mode is PreviousMode.THRESHOLD:
            if position is None:
                done(CommandResult.NO_POSITION)
                return
            if position < options.threshold_seconds * 1_000_000:
                self.media.previous(done)
                return
        state = self.media.state
        if not state.has_media:
            done(CommandResult.NO_MEDIA)
        elif state.capabilities.allows("SetPosition"):
            self.media.set_position(0, done)
        elif not state.capabilities.allows("Seek"):
            done(CommandResult.UNSUPPORTED)
        elif position is None:
            done(CommandResult.NO_POSITION)
        elif position > 0:
            self.media.seek(-position, done)
        else:
            done(CommandResult.CONFIRMED)

    def _playback_mode(self, intent: Intent, done: Completion) -> None:
        name = MODE_PROPERTIES[intent.action]
        if not self.media.write_is_declared(name):
            done(CommandResult.UNSUPPORTED)
            return

        def apply_mode(result: CommandResult) -> None:
            if not self._same_session(intent, done):
                return
            if result is not CommandResult.CONFIRMED:
                done(CommandResult.UNKNOWN_STATE if result is CommandResult.UNCONFIRMED else result)
                return
            self._dirty_modes.discard(name)
            state = self.media.state
            if not state.capabilities.allows(name):
                done(CommandResult.UNSUPPORTED)
                return

            def replied(response: CommandResult) -> None:
                if intent.target == self.media.target_generation and response in AMBIGUOUS:
                    self._dirty_modes.add(name)
                done(response)

            if intent.action == "shuffle":
                self.media.set_shuffle(not state.shuffle, replied)
            else:
                self.media.set_loop(intent.settings.options.next_loop(state.loop), replied)

        if (name in self._dirty_modes or not self.media.state.capabilities.allows(name)
                or not self.media.property_is_recent(name, PROPERTY_FRESH_SECONDS)):
            self.media.reconcile(name, apply_mode)
        else:
            apply_mode(CommandResult.CONFIRMED)

    def _volume(self, batch: list[Intent], done: Completion) -> None:
        first = batch[0]

        def adjusted(result):
            if not self._same_session(first, done):
                return
            if result is not CommandResult.CONFIRMED:
                self._volume_dirty = True
                batch.extend(self._remove_pending_volume(first.target))
                done(result)
                return
            self._volume_dirty = False
            if not self.media.state.capabilities.allows("Volume"):
                done(CommandResult.UNSUPPORTED)
                return

            def replied(response):
                if first.target == self.media.target_generation:
                    self._volume_dirty = response in AMBIGUOUS
                done(response)

            volume = self.media.state.volume
            if isinstance(first.settings.options, MuteOptions):
                self._mute(volume, first.settings.options, replied)
            else:
                requested = self._stepped(volume, batch)
                if requested == volume:
                    done(CommandResult.AT_LIMIT)
                else:
                    self.media.set_volume(requested, replied)

        if self._volume_dirty or (
            self.media.state.capabilities.allows("Volume")
            and not self.media.property_is_recent("Volume", PROPERTY_FRESH_SECONDS)
        ):
            self.media.reconcile("Volume", adjusted)
        else:
            adjusted(CommandResult.CONFIRMED)

    def _remove_pending_volume(self, target: int) -> list[Intent]:
        retained, discarded = deque(), []
        for intent in self._pending:
            if intent.target == target and intent.action in VOLUME_ACTIONS:
                discarded.append(intent)
            else:
                retained.append(intent)
        self._pending = retained
        return discarded

    @staticmethod
    def _stepped(volume: float, batch: list[Intent]) -> float:
        current = Decimal(str(volume))
        for intent in batch:
            options = intent.settings.options
            step, limit = (intent.ticks or 1) * options.step * PERCENT, options.limit * PERCENT
            if intent.action == "volumeup":
                current = max(current, min(limit, current + step))
            elif current > limit:
                current = max(limit, min(ONE, current - step))
        return float(current)

    def _mute(self, volume: float, options: MuteOptions, done: Completion) -> None:
        if volume > 0:
            self.media.set_volume(0.0, done)
            return
        if options.mode is RestoreMode.FIXED:
            restored = options.fixed_volume / 100
        else:
            restored = self._remembered
            if restored is None and self.media.state.player == SPOTIFY:
                restored = self.memory.read()
        if restored is None:
            done(CommandResult.NO_MEMORY)
        elif restored > 1:
            done(CommandResult.RESTORE_OUT_OF_RANGE)
        else:
            self.media.set_volume(restored, done)
