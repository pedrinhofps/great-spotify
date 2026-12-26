"""Uma descoberta por processo. Todas as mutações pertencem ao laço asyncio."""
from __future__ import annotations

import asyncio
from contextlib import ExitStack, suppress
from dataclasses import dataclass, field, replace
import time

from .mpris_state import Loop, MediaState, Playback, PREFIX, SPOTIFY, select_player, signed_time
from .services import CommandResult as Result
from .windows_state import EMPTY, REPEAT, Timeline, anchor, application, metadata, playback

READ_TIMEOUT = 5
COMMAND_TIMEOUT = 4
CONFIRM_SECONDS = 1
RETRY_SECONDS = 5
MAX_COVER = 4 * 1024 * 1024


@dataclass(eq=False)
class Player:
    session: object
    name: str
    owner: str
    snapshot: MediaState = EMPTY
    loaded: bool = False
    playback_changed_at: float = 0
    observed: float = 0
    subscriptions: ExitStack | None = None
    timeline: Timeline | None = None
    discarded_stamp: float = 0
    revision: int = 0
    at_notification: Timeline | None = None
    track_generation: int = 0
    art_generation: int = 0
    reading: asyncio.Task | None = None
    thumbnail: object = None
    cover: asyncio.Task | None = None
    suspect: bool = False
    retry: asyncio.Handle | None = None
    changed: asyncio.Event = field(default_factory=asyncio.Event)


def without_seek(state):
    caps = state.capabilities
    methods = caps.methods - {"Seek", "SetPosition"}
    return replace(state, capabilities=replace(caps, methods=methods, can_control=bool(methods or caps.writable)))


def listen(stack, obj, event, receive):
    loop = asyncio.get_running_loop()

    def deliver(*_):
        # Não transportar argumentos COM emprestados para outra thread.
        with suppress(RuntimeError):
            loop.call_soon_threadsafe(receive)

    token = getattr(obj, "add_" + event)(deliver)

    def remove():
        with suppress(OSError):
            getattr(obj, "remove_" + event)(token)

    stack.callback(remove)


class WindowsMedia:
    def __init__(self, native, *, clock=time.monotonic, wall=time.time):
        self.native = native
        self.clock = clock
        self.wall = wall
        self.state = EMPTY
        self.target_generation = 0
        self._serial = 0
        self._registry = {}
        self._target = None
        self._subscribers = set()
        self._observers = set()
        self._tasks = set()
        self._manager = None
        self._lifetime = None
        self._command = None

    @property
    def available(self):
        return self._target is not None and self.state.playback is not Playback.UNAVAILABLE

    @property
    def metadata_pending(self):
        return self._target is not None and self._target.reading is not None

    @property
    def players(self):
        return frozenset(p.name for p in self._registry.values())

    def _spawn(self, coro):
        task = asyncio.create_task(coro)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return task

    def start(self):
        if self._lifetime is None:
            self._lifetime = ExitStack()
            self._spawn(self._connect(self._lifetime))

    def stop(self):
        lifetime, self._lifetime = self._lifetime, None
        if lifetime is not None:
            lifetime.close()
            self._manager = None
            self._replace({})
            for task in tuple(self._tasks):
                task.cancel()

    async def aclose(self):
        self.stop()
        await asyncio.gather(*self._tasks, return_exceptions=True)

    async def _connect(self, lifetime):
        try:
            manager = await asyncio.wait_for(self.native.connect(), READ_TIMEOUT)
            if lifetime is not self._lifetime:
                return
            self._manager = manager
            listen(lifetime, manager, "SessionsChanged", lambda: self._discover(manager))
            self._discover(manager)
        except (OSError, asyncio.TimeoutError):
            self._recover(lifetime)

    def _recover(self, lifetime):
        if lifetime is not self._lifetime:
            return
        self.stop()
        self._lifetime = ExitStack()
        lifetime = self._lifetime
        handle = asyncio.get_running_loop().call_later(
            RETRY_SECONDS, lambda: self._spawn(self._connect(lifetime)))
        lifetime.callback(handle.cancel)

    def _discover(self, manager):
        if manager is not self._manager:
            return
        try:
            sessions = {}
            for session in manager.GetSessions():
                source = session.SourceAppUserModelId
                key = self.native.identity(session), source
                player = self._registry.get(key)
                if player is None:
                    self._serial += 1
                    player = Player(session, PREFIX + application(source), f"gsmtc-{self._serial}")
                sessions[key] = player
            self._replace(sessions)
        except OSError:
            self._recover(self._lifetime)

    def _replace(self, sessions):
        old, self._registry = self._registry, sessions
        candidates = [p for p in sessions.values() if p.name == SPOTIFY]
        target = candidates[0] if len(candidates) == 1 else None
        changed = self._target is not target
        if changed:
            self._target = target
            self.target_generation += 1
            self.state = target.snapshot if target else EMPTY
            if self._command:
                self._command.cancel()
        for key in old.keys() - sessions.keys():
            self._detach(old[key])
        initial = self.state
        self._sync()
        if changed and self.state is initial:
            self._publish()
        if sessions.keys() != old.keys():
            self._notify_players()

    def _sync(self):
        for player in self._registry.values():
            if player is not self._target and not self._observers:
                if player.subscriptions or player.retry:
                    self._detach(player)
            elif player.subscriptions is None and player.retry is None:
                self._attach(player)

    def _attach(self, player):
        stack = player.subscriptions = ExitStack()

        def changed(kind):
            if stack is not player.subscriptions:
                return
            if kind == "MediaPropertiesChanged":
                self._read(player)
            else:
                self._sample(player)

        try:
            for event in ("PlaybackInfoChanged", "TimelinePropertiesChanged", "MediaPropertiesChanged"):
                listen(stack, player.session, event, lambda kind=event: changed(kind))
            if self._sample(player):
                self._read(player)
        except OSError:
            self._failed(player)

    @staticmethod
    def _detach(player):
        stack, player.subscriptions = player.subscriptions, None
        if stack:
            stack.close()
        if player.retry:
            player.retry.cancel()
            player.retry = None
        for task in (player.reading, player.cover):
            if task:
                task.cancel()
        player.reading = player.thumbnail = player.cover = player.timeline = None
        player.revision += 1
        player.discarded_stamp = player.track_generation = 0
        player.loaded = False
        player.snapshot = EMPTY
        player.changed.set()

    def _failed(self, player):
        self._detach(player)
        if player is self._target:
            self.target_generation += 1
            self.state = EMPTY
            if self._command:
                self._command.cancel()
            self._publish()
        self._notify_players()

        def retry():
            player.retry = None
            if self._manager:
                self._discover(self._manager)

        player.retry = asyncio.get_running_loop().call_later(RETRY_SECONDS, retry)

    def _sample(self, player):
        before = player.snapshot
        try:
            info = player.session.GetPlaybackInfo()
            if not info:
                raise OSError()
            state = playback(info, before)
        except OSError:
            self._failed(player)
            return False
        now = player.observed = self.clock()
        try:
            raw = player.session.GetTimelineProperties()
            sample = Timeline.read(raw) if raw else None
        except (OSError, ValueError, OverflowError):
            sample = None
        if sample and player.discarded_stamp and sample.stamp <= player.discarded_stamp:
            sample = None
        state, player.timeline = anchor(before, state, player.timeline, sample, now, self.wall())
        if player.timeline is None or player.timeline.minimum >= player.timeline.maximum:
            state = without_seek(state)
        player.loaded = True
        self._update(player, replace(state, player=player.name))
        return True

    def _read(self, player):
        player.revision += 1
        if player.reading:
            player.reading.cancel()
        else:
            player.at_notification = player.timeline
        player.reading = self._spawn(self._metadata(player, player.revision))

    async def _metadata(self, player, revision):
        try:
            props = await asyncio.wait_for(self.native.metadata(player.session), READ_TIMEOUT)
            track, thumbnail = metadata(props)
        except (OSError, asyncio.TimeoutError):
            if revision == player.revision:
                self._failed(player)
            return
        if revision != player.revision:
            return
        player.reading = None
        state = player.snapshot
        changed = track.identity != state.track.identity
        # Uma nova miniatura pode chegar sem mudança nos textos. Comparar
        # enquanto a referência anterior ainda está viva (inclusive IUnknown).
        renewed = not self._same_thumbnail(player.thumbnail, thumbnail)
        if changed or renewed:
            player.suspect = bool(changed and player.track_generation and thumbnail and not renewed)
            if player.cover:
                player.cover.cancel()
            player.cover = None
            player.thumbnail = thumbnail
            if (changed and player.track_generation and player.timeline
                    and player.timeline == player.at_notification and player.timeline.position > 500_000):
                # Uma notificação de faixa pode anteceder a nova timeline.
                player.discarded_stamp = player.timeline.stamp
                player.timeline = None
                state = replace(without_seek(state), position_base_us=0, position_anchor=self.clock())
            if changed:
                player.track_generation += 1
            player.art_generation += 1
            # A chave permite uma releitura sob demanda mesmo sem Thumbnail inicial.
            url = (f"gsmtc://{player.owner}/{player.art_generation}"
                   if thumbnail or track.title or track.artist or track.album else "")
            self._update(player, replace(state, track=replace(track, art_url=url,
                         duration_us=player.timeline.duration if player.timeline else None)))
        player.changed.set()

    def _same_thumbnail(self, old, new):
        if old is new:
            return True
        if not old or not new:
            return False
        try:
            return self.native.identity(old) == self.native.identity(new)
        except OSError:
            # Uma referência expirada nunca valida o reaproveitamento da anterior.
            return False

    def _source(self, url):
        return next((p for p in self._registry.values()
                     if url and p.snapshot.track.art_url == url), None)

    def release_cover(self, url):
        player = self._source(url)
        if player and player.cover:
            player.cover.cancel()
            player.cover = None

    def current_cover(self, url):
        player = self._source(url)
        return player is not None and player.reading is None

    async def read_cover(self, url, *, refresh=False):
        player = self._source(url)
        if player is None or player.reading:
            return None
        revision = player.revision
        if refresh and (not player.cover or player.cover.done()):
            # Não aplicar propriedades atrasadas ao estado de reprodução.
            try:
                props = await asyncio.wait_for(self.native.metadata(player.session), READ_TIMEOUT)
                track, thumbnail = metadata(props)
                if (player.revision != revision or track.identity != player.snapshot.track.identity
                        or not thumbnail or player.suspect and self._same_thumbnail(player.thumbnail, thumbnail)):
                    return None
                player.thumbnail, player.suspect, player.cover = thumbnail, False, None
            except (OSError, asyncio.TimeoutError):
                return None
        if player.suspect or not player.thumbnail:
            return None
        if player.cover is None:
            player.cover = self._spawn(self._cover(player.thumbnail))
        try:
            data = await asyncio.shield(player.cover)
        except asyncio.CancelledError:
            if asyncio.current_task().cancelling():
                raise
            return None
        if revision == player.revision and player.reading is None and player.snapshot.track.art_url == url:
            return data
        return None

    async def _cover(self, thumbnail):
        try:
            data = await asyncio.wait_for(self.native.cover(thumbnail, MAX_COVER), READ_TIMEOUT)
            return data if data and len(data) <= MAX_COVER else None
        except (OSError, asyncio.TimeoutError):
            return None

    def _update(self, player, state):
        if player.snapshot == state:
            return
        if player.snapshot.playback != state.playback:
            player.playback_changed_at = self.clock()
        player.snapshot = state
        player.changed.set()
        if player is self._target:
            self.state = state
            self._publish()
        else:
            self._notify_players()

    def _publish(self):
        for receive in tuple(self._subscribers):
            receive(self.state)
        self._notify_players()

    def _notify_players(self):
        for receive in tuple(self._observers):
            receive()

    def subscribe(self, receive):
        self._subscribers.add(receive)
        return lambda: self._subscribers.discard(receive)

    def observe_players(self, receive):
        self._observers.add(receive)
        self._sync()

        def cancel():
            self._observers.discard(receive)
            self._sync()

        return cancel

    def display_state(self, mode, preferred, priority):
        selected = select_player(self._registry.values(), mode, preferred, priority)
        return selected.snapshot if selected else MediaState(status="Player indisponível.")

    def owner_for(self, state):
        return next((p.owner for p in self._registry.values() if p.loaded and p.snapshot is state), "")

    def position_us(self):
        return self.state.position_at(self.clock())

    def property_is_recent(self, name, seconds):
        return (self.available and name in {"Shuffle", "LoopStatus", "PlaybackStatus"}
                and self.clock() - self._target.observed < seconds)

    def write_is_declared(self, name):
        return name in self.state.capabilities.writable

    def set_volume(self, volume, done):
        done(Result.UNSUPPORTED)

    def reconcile(self, name, done):
        if name not in {"Shuffle", "LoopStatus", "PlaybackStatus"}:
            done(Result.UNSUPPORTED)
        elif not self._target or not self._sample(self._target) or not self.available:
            done(Result.UNAVAILABLE)
        elif name != "PlaybackStatus" and not self.write_is_declared(name):
            done(Result.UNCONFIRMED)
        else:
            done(Result.CONFIRMED)

    def play_pause(self, done):
        self._submit("Toggle", None, done)

    def next(self, done):
        self._submit("Next", None, done)

    def previous(self, done):
        self._submit("Previous", None, done)

    def seek(self, offset_us, done):
        if not signed_time(offset_us):
            done(Result.INVALID)
        elif (position := self.position_us()) is None:
            done(Result.NO_POSITION)
        else:
            self.set_position(position + offset_us, done)

    def set_position(self, position_us, done):
        if not signed_time(position_us) or position_us < 0:
            done(Result.INVALID)
        else:
            self._submit("SetPosition", position_us, done)

    def set_shuffle(self, active, done):
        if type(active) is not bool:
            done(Result.INVALID)
        else:
            self._submit("Shuffle", active, done)

    def set_loop(self, mode, done):
        if not isinstance(mode, Loop):
            done(Result.INVALID)
        else:
            self._submit("LoopStatus", mode, done)

    def cancel_command(self):
        if self._command:
            self._command.cancel()

    def _submit(self, key, value, done):
        if not self.available:
            done(Result.UNAVAILABLE)
            return
        if self._command:
            done(Result.BUSY)
            return
        generation = self.target_generation
        player = self._target

        def finish(task):
            self._command = None
            if self._lifetime is None:
                result = Result.CANCELLED
            elif generation != self.target_generation:
                result = Result.STALE
            elif task.cancelled():
                result = Result.CANCELLED
            elif task.exception():
                result = Result.FAILED
            else:
                result = task.result()
            done(result)

        self._command = self._spawn(self._execute(player, player.track_generation, key, value))
        self._command.add_done_callback(finish)

    async def _execute(self, player, track, key, value):
        # Revalidar a lista inclusive se SessionsChanged ainda estiver em trânsito.
        self._discover(self._manager)
        if player is not self._target or not self._sample(player) or not self.available:
            return Result.STALE
        state = player.snapshot
        if key == "Toggle":
            key = "Pause" if state.playback is Playback.PLAYING else "Play"
        if not state.capabilities.allows(key):
            return Result.UNSUPPORTED
        args = ()
        if key in ("Next", "Previous"):
            method = "TrySkip" + key + "Async"
        elif key in ("Play", "Pause"):
            method = "TryTogglePlayPauseAsync" if state.capabilities.allows("Toggle") else f"Try{key}Async"
        elif key == "SetPosition":
            if track != player.track_generation or player.reading:
                return Result.STALE
            if (ticks := player.timeline.ticks(value)) is None:
                return Result.INVALID
            method, args = "TryChangePlaybackPositionAsync", (ticks,)
        elif key == "Shuffle":
            method, args = "TryChangeShuffleActiveAsync", (value,)
        else:
            mode = next(number for number, item in REPEAT.items() if item is value)
            method, args = "TryChangeAutoRepeatModeAsync", (mode,)
        if key in ("Shuffle", "LoopStatus") and self._matches(player, key, value, state):
            # Valor fixo já atingido ou mudança externa entre a fila e o despacho.
            return Result.CONFIRMED
        try:
            accepted = await asyncio.wait_for(self.native.command(player.session, method, *args), COMMAND_TIMEOUT)
            if not accepted:
                return Result.FAILED
            return await self._confirm(player, key, value, state, track)
        except asyncio.TimeoutError:
            return Result.TIMEOUT
        except OSError as error:
            return Result.DENIED if error.errno in (5, -2147024891) else Result.FAILED

    def _matches(self, player, key, value, before):
        state = player.snapshot
        if key == "Shuffle":
            return state.shuffle is value
        if key == "LoopStatus":
            return state.loop is value
        if key in ("Play", "Pause"):
            return state.playback is (Playback.PLAYING if key == "Play" else Playback.PAUSED)
        if key == "SetPosition":
            position = state.position_at(self.clock())
            return (position is not None and abs(position - value) <= 500_000
                    and (state.position_base_us != before.position_base_us
                         or state.position_anchor != before.position_anchor
                         or before.position_at(self.clock()) == value))
        return state.track.identity != before.track.identity and bool(
            state.track.title or state.track.artist or state.track.album)

    async def _confirm(self, player, key, value, before, track):
        # Uma resposta True só aceita o pedido. Nunca repetir a escrita.
        loop = asyncio.get_running_loop()
        deadline = loop.time() + CONFIRM_SECONDS
        for attempt in range(2):
            if player is not self._target or not self._sample(player):
                return Result.STALE
            if (key in ("Next", "Previous") and not player.reading
                    and player.snapshot.track.identity == before.track.identity):
                self._read(player)
            while player is self._target:
                if key == "SetPosition" and player.track_generation != track:
                    return Result.STALE
                if self._matches(player, key, value, before) and not (
                        key in ("Next", "Previous", "SetPosition") and player.reading):
                    return Result.CONFIRMED
                player.changed.clear()
                remaining = deadline - loop.time()
                if remaining <= 0:
                    break
                try:
                    await asyncio.wait_for(player.changed.wait(), remaining)
                except asyncio.TimeoutError:
                    break
            if not attempt:
                deadline = loop.time() + 0.15
        return Result.UNCONFIRMED
