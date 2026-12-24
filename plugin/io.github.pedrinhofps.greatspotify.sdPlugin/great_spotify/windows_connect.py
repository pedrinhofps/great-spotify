"""Volume Connect. Recebe a SpotifyApi compartilhada e um vínculo local de confiança."""
import asyncio
from dataclasses import dataclass
import hashlib
import time

from . import storage
from .mpris_state import MediaState, Playback, SPOTIFY, Track
from .services import CommandResult as Result
from .settings import MuteOptions, RestoreMode
from .spotify_playlists import PLAY, READ_PLAYER, parse_device, parse_state
from .volume_memory import VolumeMemory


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


class Rejected(Exception):
    def __init__(self, result):
        self.result = result


class ConnectVolume:
    def __init__(self, api, media, resolve, directory):
        self.api, self.media, self.resolve = api, media, resolve
        self.directory = directory
        self.identity = resolve if hasattr(resolve, "verify") else None
        self.target_generation = 0
        self.binding = self.percent = self.desired = None
        self.listeners = set()
        self.task = self.poll = self.unsubscribe = None
        self.polling = False
        self.blocked_until = self.next_batch = 0

    def _local(self):
        b = self.resolve()
        state = self.media.state
        if (isinstance(b, LocalBinding) and len(b.device) == 3 and b.account and b.owner and b.track and self.media.available
                and b.generation == self.api.session.generation
                and b.media_generation == self.media.target_generation
                and b.owner == self.media.owner_for(state) and state.player == SPOTIFY
                and b.local_track == state.track
                and state.playback in (Playback.PLAYING, Playback.PAUSED)):
            return b

    @property
    def available(self):
        return self.percent is not None and self.binding == self._local()

    @property
    def state(self):
        if not self.available:
            return MediaState()
        return MediaState(volume=self.percent / 100, muted=self.percent == 0)

    def subscribe_volume(self, notify):
        self.listeners.add(notify)
        return lambda: self.listeners.discard(notify)

    def start(self):
        self.unsubscribe = self.media.subscribe(self._changed)
        if self.identity:
            self.identity.listeners.add(self._from_identity)
            self._from_identity()
        else:
            self._schedule(0)

    def _from_identity(self):
        b = self._local()
        if not b or self.identity.level is None:
            self._publish(None, None)
        elif not self.task:
            self._publish(b, self.identity.level, external=True)

    def _changed(self, *_):
        if self.binding != self._local():
            self._publish(None, None)
            if not self.task:
                self._schedule(.25)

    def _schedule(self, seconds=15):
        if self.poll:
            self.poll.cancel()
        if self.unsubscribe and not self.identity:
            delay = max(seconds, self.blocked_until - time.monotonic())
            self.poll = asyncio.get_running_loop().call_later(delay, self._refresh)

    def _refresh(self):
        self.poll = None
        if not self.task:
            self.polling = True
            self.task = asyncio.create_task(self._run(None, None, None, lambda: True, None))

    def close(self):
        if self.identity:
            self.identity.listeners.discard(self._from_identity)
        if self.unsubscribe:
            self.unsubscribe()
            self.unsubscribe = None
        if self.poll:
            self.poll.cancel()
            self.poll = None
        if self.task:
            self.task.cancel()
        self._publish(None, None)
        self.listeners.clear()

    def _memory(self, binding):
        key = "\0".join((binding.account, *binding.device))
        memory = VolumeMemory(self.directory / "connect" / hashlib.sha256(key.encode()).hexdigest())
        storage.check_path(memory.path)
        return memory

    def _publish(self, binding, percent, *, external=False):
        if (binding, percent) == (self.binding, self.percent):
            return
        if binding != self.binding or external:
            self.target_generation += 1
        self.binding, self.percent = binding, percent
        if percent:
            try:
                memory = self._memory(binding)
                if memory.read() != percent / 100:
                    memory.write(percent / 100)
            except OSError:
                pass
        for notify in tuple(self.listeners):
            notify()

    async def _request(self, path, guard, query=None):
        if not guard():
            raise Rejected(Result.STALE)
        future = asyncio.get_running_loop().create_future()

        def receive(result):
            if not future.done():
                future.set_result(result)

        cancel = self.api.request("PUT" if query else "GET", "/me/player" + path, receive,
                                  query=query, scopes=PLAY if query else READ_PLAYER,
                                  before_send=guard)
        try:
            response = await asyncio.wait_for(future, 6)
        except (asyncio.CancelledError, TimeoutError):
            cancel()
            raise
        if response.error in ("rate_limited", "quota_exceeded"):
            delay = response.retry_after or (60 if response.error == "quota_exceeded" else 1)
            self.blocked_until = time.monotonic() + delay
        if not guard():
            raise Rejected(Result.STALE)
        if response.error:
            raise Rejected({"timeout": Result.TIMEOUT, "forbidden": Result.DENIED,
                            "unauthorized": Result.DENIED, "insufficient_scope": Result.DENIED,
                            "not_found": Result.UNAVAILABLE, "rate_limited": Result.BUSY,
                            "quota_exceeded": Result.BUSY}.get(response.error, Result.FAILED))
        if response.status != (204 if query else 200):
            raise Rejected(Result.UNCONFIRMED)
        return response.data

    async def _read(self, binding, guard):
        listing = await self._request("/devices", guard)
        rows = listing.get("devices") if isinstance(listing, dict) else None
        if not isinstance(rows, list) or not all(isinstance(r, dict) for r in rows):
            raise Rejected(Result.UNAVAILABLE)
        matches = [r for r in rows if r.get("id") == binding.device[0] or r.get("is_active") is True]
        device = parse_device(matches[0]) if len(matches) == 1 else None
        if not device or not device.local_candidate or not device.volume or device.signature != binding.device:
            raise Rejected(Result.STALE)
        data = await self._request("", guard)
        state = parse_state(data)
        pos = self.media.position_us()
        volume = matches[0].get("volume_percent")
        if (not state or state.device != device or not state.track or state.track != binding.track
                or state.playing is not (self.media.state.playback is Playback.PLAYING)
                or pos is None or state.position is None or abs(pos // 1000 - state.position) > 3000
                or type(volume) is not int or not 0 <= volume <= 100 or volume != state.volume):
            raise Rejected(Result.STALE)
        return volume

    async def _verified(self, binding):
        from gi.repository import Gio
        cancel = Gio.Cancellable()
        ready = asyncio.get_running_loop().create_future()

        def received(live, state, level, error):
            if not ready.done():
                ready.set_result((live, state, level, error))

        self.identity.verify(binding, cancel, received)
        try:
            live, state, level, error = await asyncio.wait_for(ready, 4)
        except (asyncio.CancelledError, TimeoutError):
            cancel.cancel()
            raise
        if not live or level is None:
            raise Rejected(Result.BUSY if error == "rate_limited" else Result.UNAVAILABLE)
        return live, state.device, level

    async def _confirm(self, binding, device, guard):
        # A leitura de estado já devolve o dispositivo completo. Nunca reutilizar
        # esta resposta no lugar da listagem obrigatória antes da próxima escrita.
        from .windows_identity import matches
        raw = await self._request("", guard)
        state = matches(raw, self.media, device)
        if (not state or state.track != binding.track or state.volume is None or state.volume > 100):
            raise Rejected(Result.UNCONFIRMED)
        return state.volume

    def batch_delay(self):
        # Primeira janela curta. Durante a rajada, limitar também a cadência.
        return max(.035, self.next_batch - time.monotonic())

    def submit_batch(self, generation, options, stepped, current, done):
        if self.task:
            if self.polling:
                # A fila comum já impede um segundo lote simultâneo.
                def after_poll(_):
                    if not self.unsubscribe or not current():
                        done(Result.CANCELLED)
                    elif generation != self.target_generation:
                        done(Result.STALE)
                    else:
                        self.submit_batch(generation, options, stepped, current, done)
                self.task.add_done_callback(after_poll)
            else:
                done(Result.BUSY)
            return
        self.next_batch = time.monotonic() + .20
        task = self.task = asyncio.create_task(self._run(generation, options, stepped, current, done))

        def cancelled(finished):
            # Cancelamento antes da primeira execução não entra no finally.
            if finished.cancelled() and self.task is finished:
                self.task = None
                done(Result.CANCELLED)

        task.add_done_callback(cancelled)

    async def _run(self, generation, options, stepped, current, done):
        outcome = Result.FAILED
        binding = None
        try:
            binding = self._local()

            def guard():
                return bool(binding and self.unsubscribe and current() and binding == self._local()
                            and (generation is None or generation == self.target_generation))

            if not binding or time.monotonic() < self.blocked_until:
                raise Rejected(Result.UNAVAILABLE)
            live = lambda: True
            if self.identity:
                live, device, before = await self._verified(binding)
                if not guard() or not live():
                    raise Rejected(Result.STALE)
            else:
                before = await self._read(binding, guard)
            changed = before != self.percent or binding != self.binding
            self._publish(binding, before, external=changed)
            if generation is None:
                return
            if changed or not guard():
                outcome = Result.STALE
                return
            if isinstance(options, MuteOptions):
                if before:
                    wanted = 0
                elif options.mode is RestoreMode.FIXED:
                    wanted = options.fixed_volume
                else:
                    saved = self._memory(binding).read()
                    if not saved or not 0 < saved <= 1:
                        outcome = Result.NO_MEMORY
                        return
                    wanted = round(saved * 100)
            else:
                wanted = round(stepped(before / 100) * 100)
            if wanted == before:
                outcome = Result.AT_LIMIT
                return
            self.desired = wanted
            deadline = time.monotonic() + 2
            if self.identity:
                self.identity.defer_poll()
            await self._request("/volume", lambda: live() and guard() and time.monotonic() < deadline,
                                dict(device_id=binding.device[0], volume_percent=wanted))
            if self.identity:
                confirmed = await self._confirm(binding, device, guard)
                self.identity.level = confirmed
            else:
                confirmed = await self._read(binding, guard)
            self._publish(binding, confirmed, external=confirmed != wanted)
            outcome = Result.CONFIRMED if confirmed == wanted else Result.UNCONFIRMED
        except (Rejected, TimeoutError, OSError, asyncio.CancelledError) as error:
            self._publish(None, None)
            if isinstance(error, Rejected):
                outcome = error.result
            elif isinstance(error, asyncio.CancelledError):
                outcome = Result.CANCELLED
            elif isinstance(error, TimeoutError):
                outcome = Result.TIMEOUT
        finally:
            self.polling = False
            self.desired = self.task = None
            self._schedule(.25 if outcome is Result.STALE and self.unsubscribe and self._local() != binding else 15)
            if done:
                done(outcome)
