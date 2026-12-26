"""Volume experimental por RangeValue. A leitura é a única fonte para os LCDs."""
import asyncio
from concurrent.futures import ThreadPoolExecutor

from .mpris_state import MediaState
from .services import CommandResult as Result
from .settings import MuteOptions, RestoreMode
from .volume_memory import VolumeMemory


class LocalVolume:
    def __init__(self, access, directory):
        self.access = access
        self.memory = VolumeMemory(directory / "desktop")
        self.worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix="SpotifyUIA")
        self.listeners = set()
        self.target_generation = 0
        self.sample = self.poll = self.command = None
        self.demand = False
        self.message = "Procurando a barra do Spotify Desktop…"

    @property
    def available(self):
        return self.sample is not None

    @property
    def state(self):
        if self.sample is None:
            return MediaState()
        value = self.sample[1]
        return MediaState(volume=value, muted=value == 0)

    def subscribe_volume(self, notify):
        self.listeners.add(notify)
        return lambda: self.listeners.discard(notify)

    def _publish(self, sample, message=""):
        if sample is None:
            message = "Volume indisponível. Abra o Spotify Desktop e deixe a barra visível."
        elif not message:
            message = f"Barra do Spotify em {round(100 * sample[1])}%. Confira se o som sai neste computador."
        if self.sample == sample and self.message == message:
            return
        old = self.sample
        if not old or not sample or old[0] != sample[0]:
            self.target_generation += 1
        elif old[1] > 0 and sample[1] == 0:
            self.memory.write(old[1])
        self.sample, self.message = sample, message
        for notify in tuple(self.listeners):
            notify()

    def sync(self, wanted):
        if wanted == self.demand:
            return
        self.demand = wanted
        if wanted:
            self.poll = asyncio.create_task(self._observe())
        else:
            self.poll.cancel()
            self.poll = None
            if self.command:
                self.command.cancel()
            self.target_generation += 1
            self.sample = None
            self.message = "Procurando a barra do Spotify Desktop…"

    async def _access(self, *args):
        try:
            return await asyncio.get_running_loop().run_in_executor(self.worker, self.access, *args)
        except (OSError, ValueError, RuntimeError):
            return None

    async def _observe(self):
        while self.demand:
            if not self.command:
                revision = self.target_generation
                sample = await self._access()
                if not self.command and revision == self.target_generation and sample != self.sample:
                    self._publish(sample)
                elif not self.command and sample is None and self.sample is None:
                    self._publish(None)
            await asyncio.sleep(1.25)

    def batch_delay(self, action, options):
        # Se a barra arredondar uma queda curta para cima, a primeira escrita
        # pode ficar sem confirmação e invalidar o restante do giro. Junte os
        # eventos antes da leitura, sem ampliar o passo nem reenviar o lote.
        if action == "volumedown" and options.step / 100 < getattr(self.sample, "small_change", 0):
            return .120
        return .035

    def submit_batch(self, generation, options, stepped, current, finish):
        async def run():
            return await self._change(generation, options, stepped, current)

        def complete(task):
            self.command = None
            if task.cancelled():
                result = Result.CANCELLED
            elif task.exception():
                result = Result.FAILED
            else:
                result = task.result()
            finish(result)

        self.command = asyncio.create_task(run())
        self.command.add_done_callback(complete)

    async def _change(self, generation, options, stepped, current):
        def valid():
            return self.demand and generation == self.target_generation and current()

        before = await self._access()
        if not valid():
            return Result.CANCELLED
        self._publish(before)
        if not before or not valid():
            return Result.STALE
        key, value = before[:2]
        if isinstance(options, MuteOptions):
            if value > 0:
                desired = 0.
            elif options.mode is RestoreMode.FIXED:
                desired = options.fixed_volume / 100
            else:
                desired = self.memory.read()
                if desired is None or not 0 < desired <= 1:
                    self._publish(before, "Sem volume anterior. Escolha um valor fixo para restaurar.")
                    return Result.NO_MEMORY
        else:
            desired = round(stepped(value), 6)
        if desired == value:
            self._publish(before, f"Sem envio. Confira o limite de {options.limit}% ou os giros opostos. "
                                  f"Barra em {value:.1%}.")
            return Result.AT_LIMIT

        # Um único SetValue por lote. A releitura cria um novo elemento UIA
        # e verifica se o valor se manteve em duas amostras consecutivas.
        sent = await self._access(before, desired, valid)
        if not valid():
            return Result.CANCELLED
        confirmed = False
        for delay in ((.09, .18, .32, .55, .55) if sent else (0,)):
            await asyncio.sleep(delay)
            after = await self._access()
            if not valid():
                return Result.CANCELLED
            if not after or after[0] != key:
                self._publish(after)
                return Result.STALE
            # O provedor pode publicar níveis intermediários antes de estabilizar.
            # read() e o alvo já usam a mesma precisão de seis casas decimais.
            if sent and after[1] == desired:
                if confirmed:
                    self._publish(after, f"Barra relida em {round(100 * after[1])}%. Confira também no Spotify.")
                    return Result.CONFIRMED
                confirmed = True
            else:
                confirmed = False
        # Descartar giros pendentes depois de uma escrita sem confirmação.
        self.target_generation += 1
        reason = ("Enviado, sem duas leituras estáveis" if sent else
                  "Sem envio, a barra mudou" if sent is False else "Falha no acesso à barra")
        step = getattr(before, "small_change", 0)
        detail = f" Passo anunciado pela barra {100 * step:g} p.p." if step else ""
        self._publish(after, f"Ajuste não confirmado. {reason}. "
                             f"Inicial {value:.1%}, alvo {desired:.1%}, leitura {after[1]:.1%}.{detail}")
        return Result.UNCONFIRMED

    async def aclose(self):
        tasks = [task for task in (self.command, self.poll) if task]
        self.sync(False)
        await asyncio.gather(*tasks, return_exceptions=True)
        self.worker.shutdown(wait=True, cancel_futures=True)
