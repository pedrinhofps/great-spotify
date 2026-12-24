"""Uma descoberta por processo. Todas as mutações pertencem ao laço asyncio."""
from __future__ import annotations

import asyncio
from contextlib import ExitStack, suppress
from dataclasses import dataclass, field, replace
import time

from .mpris_state import MediaState, Playback, PREFIX, SPOTIFY, select_player
from .windows_state import EMPTY, Timeline, anchor, application, metadata, playback

READ_TIMEOUT = 5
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
    reading: asyncio.Task | None = None
    thumbnail: object = None
    cover: asyncio.Task | None = None
    retry: asyncio.Handle | None = None
    changed: asyncio.Event = field(default_factory=asyncio.Event)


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
        player.discarded_stamp = 0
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
            caps = state.capabilities
            state = replace(state, capabilities=replace(caps, methods=caps.methods - {"Seek", "SetPosition"}))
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
        if changed or bool(thumbnail) != bool(player.thumbnail):
            if player.cover:
                player.cover.cancel()
            player.cover = None
            player.thumbnail = thumbnail
            if (changed and player.track_generation and player.timeline
                    and player.timeline == player.at_notification):
                # Uma notificação de faixa pode anteceder a nova timeline.
                player.discarded_stamp = player.timeline.stamp
                player.timeline = None
                state = replace(state, position_base_us=0, position_anchor=self.clock())
            player.track_generation += 1
            url = f"gsmtc://{player.owner}/{player.track_generation}" if thumbnail else ""
            self._update(player, replace(state, track=replace(track, art_url=url,
                         duration_us=player.timeline.duration if player.timeline else None)))
        player.changed.set()

    async def read_cover(self, url):
        player = next((p for p in self._registry.values()
                       if url and p.snapshot.track.art_url == url), None)
        if player is None:
            return None
        revision = player.revision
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
            return await asyncio.wait_for(self.native.cover(thumbnail, MAX_COVER), READ_TIMEOUT)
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
