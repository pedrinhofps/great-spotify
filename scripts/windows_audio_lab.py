"""Opt-in WASAPI x64. Só o cliente silencioso criado aqui pode receber comandos."""
import asyncio
from contextlib import ExitStack, contextmanager
import ctypes as c
import gc
import json
import os
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
import time
from uuid import uuid4

from great_spotify.windows_audio import (CONTROL, DEVICES, ENUMERATOR, MANAGER, SIMPLE,
                                         CoreAudio, outputs, process, read, sessions)
from great_spotify.windows_com import F, I, P, U, Ref, _live, guid, ole
from great_spotify.windows_native import apartment, WinRT
from great_spotify.windows_volume import WindowsVolume
from great_spotify.windows_media import WindowsMedia
from great_spotify.controls import PlaybackControls
from great_spotify.services import CommandResult
from great_spotify.settings import ACTION_PREFIX, read_settings

CLIENT = "1CB9AD4C-DBFA-4C32-B178-C2F568A703B2"
RENDER = "F294ACFC-3146-4483-A7BF-ADDCA7C260E2"
SESSION = "F4B1A599-7266-4319-A8CA-E70ACB11E8CD"
ENDPOINT_READ = "5CDF2C82-841E-4546-9722-0CF74078229A"


def require(test, message):
    if not test:
        raise RuntimeError(message)


def snapshot():
    """Não imprimir IDs, valores do mixer nem dados de aplicativos."""
    masters, values = {}, {}
    with Ref.create(ENUMERATOR, DEVICES) as devices:
        for output, device in outputs(devices):
            with device.activate(ENDPOINT_READ) as master:
                masters[output] = master.get(9, F), master.get(15, I)
            with device.activate(MANAGER) as manager:
                for control in sessions(manager):
                    if control.get(3, I) != 2:
                        with control.query(SIMPLE) as simple:
                            values[control.text(13)] = read(simple)
    return masters, values


@contextmanager
def silent():
    with ExitStack() as stack:
        own = stack.enter_context
        devices = own(Ref.create(ENUMERATOR, DEVICES))
        device = own(devices.interface(4, (I, I), 0, 1))
        client = own(device.activate(CLIENT))
        fmt = client.get(8, P)
        try:
            # Shared, NOPERSIST, sem CROSSPROCESS, sem captura, GUID novo.
            client.call(3, (I, U, c.c_longlong, c.c_longlong, P, P),
                        0, 0x80000, 1_000_000, 0, fmt, guid(uuid4()))
        finally:
            ole.CoTaskMemFree(fmt)
        control = own(own(client.interface(14, (P,), guid(SESSION))).query(CONTROL))
        pid = U()
        require(control.call(14, (P,), c.byref(pid)) == 0 and pid.value == os.getpid(), "PID inválido")
        simple = own(client.interface(14, (P,), guid(SIMPLE)))
        render = own(client.interface(14, (P,), guid(RENDER)))
        count = client.get(4, U)
        render.get(3, P, (U,), count)
        render.call(4, (U, U), count, 2)  # AUDCLNT_BUFFERFLAGS_SILENT
        client.call(10)
        stack.callback(client.call, 11)
        yield control.text(13), simple


class OwnMixer(CoreAudio):
    instance = None
    inactive = 0

    def _changed(self, slot, *args):
        if slot == 8 and args[0] in (0, 2):
            self.inactive += 1
        super()._changed(slot, *args)

    def _identify(self, pid, control):
        if pid == os.getpid() and control.text(13) == self.instance:
            return "laboratorio", process(pid)[2]
        return None, 0

    def write(self, expected, field, value):
        require(expected.target.pid == os.getpid() and expected.target.instance == self.instance,
                "Destino fora da fixture")
        sent = super().write(expected, field, value)
        self.last_effect = time.perf_counter()
        return sent


def resources():
    data = (c.c_size_t * 12)()
    require(c.windll.psapi.GetProcessMemoryInfo(P(-1), c.byref(data), c.sizeof(data)), "Memória")
    return dict(ws=round(data[2]/1048576, 3), private=round(data[9]/1048576, 3),
                peak_ws=round(data[1]/1048576, 3), sinks=len(_live))


async def wait_for(predicate):
    for _ in range(250):
        if predicate():
            return
        await asyncio.sleep(.01)
    raise TimeoutError("Estado de sessão não observado.")


def percentiles(samples):
    return [round(value, 3) for value in (median(samples), sorted(samples)[int(.95*len(samples)+.9999)-1])]


async def exercise(volume, queue, report, owned):
    mixer = volume.native

    def command(kind, step=1, limit=None, **kwargs):
        future = asyncio.get_running_loop().create_future()
        action = ACTION_PREFIX + kind
        raw = dict(schemaVersion=2, volumeStep=step, **kwargs)
        if limit is not None:
            raw["volumeLimit"] = limit
        queue.submit(action, read_settings(raw, action), future.set_result)
        return future

    async def batch(kind, count=1, **kwargs):
        start = time.perf_counter()
        mixer.started = start
        results = await asyncio.gather(*(command(kind, **kwargs) for _ in range(count)))
        require(all(r is CommandResult.CONFIRMED for r in results), f"{kind} {count} {results[0].name} {volume.level}")
        return (time.perf_counter() - start) * 1000

    def verify(level, muted=False):
        require(abs(volume.level-level) < .000002 and volume.muted == muted, "Estado divergente")
        require(read(second) == untouched, "Outra sessão sintética mudou")

    with silent() as (other, second), silent() as (instance, first):
        require(other != instance, "Instâncias coincidentes")
        owned.update((instance, other))
        untouched = read(second)
        mixer.instance = instance
        # A própria criação deve acordar o observador de sessões.
        await wait_for(lambda: volume.available)
        external = guid(uuid4())
        first.call(3, (F, P), .4, external)
        await wait_for(lambda: volume.level == F(.4).value)
        report["first_ms"] = round(await batch("volumeup", step=8), 3)
        verify(.48)
        await batch("volumedown", step=5)
        verify(.43)
        await batch("volumeup", step=60, limit=80)
        verify(.8)
        await batch("volumedown", step=90, limit=10)
        verify(.1)
        await batch("mute")
        verify(.1, True)
        first.call(3, (F, P), .7, external)
        await wait_for(lambda: volume.level == F(.7).value)
        await batch("mute")
        verify(.7)
        first.call(5, (I, P), True, external)
        await wait_for(lambda: volume.muted)
        await batch("mute", restoreMode="fixed", restoreVolume=20)
        verify(.2)
        before = mixer.writes
        singles = [await batch("volumeup" if i % 2 == 0 else "volumedown") for i in range(40)]
        report["single_ms"] = percentiles(singles)
        report["single_writes"] = mixer.writes - before
        report["during"] = resources()
        before = mixer.writes
        bursts = []
        report["batches"] = []
        for n in (1, 3, 10, 50, 100):
            first.call(3, (F, P), 0, external)
            await wait_for(lambda: volume.level == 0)
            for _ in range(10):
                for kind, expected in (("volumeup", n), ("volumedown", 0)):
                    initial = round(volume.level * 100)
                    writes = mixer.writes
                    elapsed = await batch(kind, n)
                    bursts.append(elapsed)
                    verify(expected / 100)
                    report["batches"].append([n, n, mixer.writes - writes, 0, initial, expected,
                                              round(volume.level * 100),
                                              round((mixer.last_effect - mixer.started)*1000, 3),
                                              round(elapsed, 3)])
        report["burst_ms"] = percentiles(bursts)
        report["last_100_ms"] = round(bursts[-1], 3)
        report["burst_writes"] = mixer.writes - before
        report["after"] = resources()
        # Uma reabertura do serviço não pode modificar a sessão existente.
        for i in range(20):
            volume.close()
            require(not _live, "Inscrições retidas")
            volume.start()
            verify(0)
        report["reopen"] = resources()
    # O mesmo processo continua vivo. Inativo não implica expirado.
    await wait_for(lambda: mixer.inactive >= 1)
    with silent() as (instance, simple):
        owned.add(instance)
        mixer.instance = instance
        await wait_for(lambda: volume.available and volume.sample.target.instance == instance)
        await wait_for(lambda: mixer.watches[volume.sample.target][0].get(3, I) == 1)
        simple.call(3, (F, P), .65, external)
        await wait_for(lambda: volume.level == F(.65).value)
        await batch("mute")
        require(read(simple)[1], "Mudo não confirmado")
    await wait_for(lambda: not volume.available or mixer.watches[volume.sample.target][0].get(3, I) != 1)
    report["inactive_events"] = mixer.inactive
    report["writes"] = mixer.writes


async def run():
    from great_spotify.runtime import load_manifest
    from great_spotify.render import VisualEngine
    from great_spotify.visual_assets import AssetStore

    report = {}
    owned = set()
    before = snapshot()
    with TemporaryDirectory() as path:
        media = WindowsMedia(WinRT())
        media.start()
        volume = WindowsVolume(OwnMixer(), Path(path))
        queue = PlaybackControls(media, None, volume=volume)
        try:
            volume.start()
            queue.open()
            engine = VisualEngine(AssetStore(Path(path)))
            require(len(load_manifest()["Actions"]) == 11, "Manifesto")
            await asyncio.sleep(.5)
            require(media._manager is not None, "GSMTC indisponível")
            report["ready"] = resources()
            cpu = time.process_time()
            start = time.monotonic()
            await asyncio.sleep(4)
            report["idle_cpu"] = round(100*(time.process_time()-cpu)/(time.monotonic()-start), 3)
            report["stable"] = resources()
            await exercise(volume, queue, report, owned)
        finally:
            queue.close()
            volume.close()
            await media.aclose()
        await asyncio.sleep(.3)
        gc.collect()
        report["closed"] = resources()
        require(not _live, "Inscrições após fechamento")
    after = snapshot()
    require(before[0] == after[0], "Endpoint mudou")
    require(before[1] == {k: v for k, v in after[1].items() if k not in owned}, "Conjunto ou estado de sessões mudou")
    report.update(outputs=len(before[0]), unchanged=len(before[1]))
    print(json.dumps(report))


if __name__ == "__main__":
    with apartment():
        asyncio.run(run())
