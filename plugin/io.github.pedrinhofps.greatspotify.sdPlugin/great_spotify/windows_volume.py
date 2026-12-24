"""Nível e mudo de sessão no mesmo laço da fila de comandos."""
import asyncio
from contextlib import suppress
from ctypes import c_float
import hashlib
from pathlib import Path

from . import storage
from .mpris_state import MediaState
from .services import CommandResult as Result
from .settings import MuteOptions, RestoreMode
from .volume_memory import VolumeMemory


class WindowsVolume:
    def __init__(self, native, directory: Path):
        self.native = native
        self.directory = directory
        self.target_generation = 0
        self.sample = self.memory = self.remembered = None
        self.loop = self.refresh = self.retry = self.guard = None
        self.listeners = set()

    @property
    def available(self):
        return self.sample is not None

    @property
    def level(self):
        return self.sample.level if self.sample else None

    @property
    def muted(self):
        return self.sample.muted if self.sample else None

    @property
    def state(self):
        return MediaState(volume=self.level, muted=self.muted)

    def subscribe_volume(self, receive):
        self.listeners.add(receive)
        return lambda: self.listeners.discard(receive)

    def start(self):
        self.loop = asyncio.get_running_loop()
        self._connect()

    def _connect(self):
        self.retry = None
        try:
            self.native.start(self._wake)
        except OSError:
            self._failed()
        else:
            self._read()

    def _failed(self):
        self.native.close()
        self._update(None)
        if self.loop and not self.retry:
            self.retry = self.loop.call_later(5, self._connect)

    def _wake(self):
        loop = self.loop
        if loop:
            with suppress(RuntimeError):
                loop.call_soon_threadsafe(self._schedule)

    def _schedule(self):
        if self.loop and not self.retry and not self.refresh:
            self.refresh = self.loop.call_later(.012, self._read)

    def _reconcile(self):
        self.guard = None
        self._read()

    def _read(self):
        if self.refresh:
            self.refresh.cancel()
            self.refresh = None
        if not self.loop or self.retry:
            return
        try:
            sample = self.native.scan()
        except OSError:
            self._failed()
        else:
            self._update(sample)
            # Nem toda transição para inativa é notificada pelo driver.
            if not self.guard and self.loop:
                self.guard = self.loop.call_later(15, self._reconcile)

    def _save(self):
        if self.memory and self.remembered:
            try:
                storage.check_path(self.memory.path)
                if self.memory.read() != self.remembered:
                    self.memory.write(self.remembered)
            except OSError:
                self.memory = None

    def _update(self, sample):
        old = self.sample
        if old == sample:
            return
        target = sample.target if sample else None
        if target != (old.target if old else None):
            self._save()
            self.target_generation += 1
            self.memory = self.remembered = None
            if target:
                # A instância e o PID são efêmeros. Não gravar IDs nem caminhos.
                scope = "\0".join((target.client, target.output, target.session))
                digest = hashlib.sha256(scope.encode("utf8")).hexdigest()
                memory = VolumeMemory(self.directory / "mixer" / digest)
                try:
                    storage.check_path(memory.path)
                except OSError:
                    pass
                else:
                    self.memory = memory
                    self.remembered = memory.read()
        self.sample = sample
        if self.level:
            self.remembered = self.level
        if sample and (sample.muted or not sample.level):
            self._save()
        for notify in tuple(self.listeners):
            notify()

    def close(self):
        self.loop = None
        for handle in (self.refresh, self.retry, self.guard):
            if handle:
                handle.cancel()
        self.refresh = self.retry = self.guard = None
        self.native.close()
        self._update(None)
        self.listeners.clear()

    def _write(self, field, value):
        before = self.sample
        if field == "level" and value != before.level:
            value = c_float(value).value
        if getattr(before, field) == value:
            return Result.AT_LIMIT
        try:
            sent = self.native.write(before, field, value)
        except OSError:
            self._read()
            return Result.FAILED
        self._read()
        if not self.sample or self.sample.target != before.target:
            return Result.STALE
        other = "muted" if field == "level" else "level"
        if (not sent or getattr(self.sample, field) != value
                or getattr(self.sample, other) != getattr(before, other)):
            return Result.UNCONFIRMED
        return Result.CONFIRMED

    def apply(self, generation, options, stepped):
        # Releitura mesmo depois de uma falha parcial. Nunca repetir um setter.
        self._read()
        if generation != self.target_generation or not self.sample:
            return Result.STALE
        if not isinstance(options, MuteOptions):
            # 10% chega como 0.10000000149. Reconhecer apenas a representação
            # float32 exata do ponto inteiro, preservando ajustes fracionários.
            grid = round(self.level * 100) / 100
            base = grid if c_float(grid).value == self.level else self.level
            return self._write("level", stepped(base))
        if self.level and not self.muted:
            return self._write("muted", True)
        value = (options.fixed_volume / 100 if options.mode is RestoreMode.FIXED
                 else self.level or self.remembered)
        if not value:
            return Result.NO_MEMORY
        if not 0 < value <= 1:
            return Result.RESTORE_OUT_OF_RANGE
        # Com zero sem mudo o próprio setter já restaura. Com mudo, nunca
        # abrir o som antes de confirmar o nível na mesma instância.
        if value != self.level and c_float(value).value != self.level:
            result = self._write("level", value)
            if result is not Result.CONFIRMED or not self.muted:
                return result
        return self._write("muted", False)

    def set_muted(self, muted, done):
        self._direct("muted", muted, done)

    def set_volume(self, volume, done):
        self._direct("level", volume, done)

    def _direct(self, field, value, done):
        generation = self.target_generation
        self._read()
        if not self.available or generation != self.target_generation:
            done(Result.STALE)
        elif (field == "muted" and type(value) is not bool or field == "level"
              and (type(value) not in (int, float) or not 0 <= value <= 1)):
            done(Result.INVALID)
        else:
            done(self._write(field, value))
