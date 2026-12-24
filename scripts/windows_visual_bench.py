"""Métricas do runtime UCRT64 com fontes fictícias e host local. Sem comandos pessoais."""
import asyncio
import ctypes
import gc
import json
import os
from pathlib import Path
import statistics
from tempfile import TemporaryDirectory
import time

from great_spotify.windows_native import apartment

clock = time.perf_counter


def resources():
    gc.collect()
    pointer = ctypes.c_void_p
    data = (ctypes.c_size_t * 12)()
    if not ctypes.windll.psapi.GetProcessMemoryInfo(pointer(-1), ctypes.byref(data), ctypes.sizeof(data)):
        raise ctypes.WinError()
    kernel = ctypes.windll.kernel32
    kernel.CreateToolhelp32Snapshot.restype = pointer
    snapshot = pointer(kernel.CreateToolhelp32Snapshot(4, 0))
    record = (ctypes.c_uint * 7)(28)
    threads = 0
    try:
        valid = kernel.Thread32First(snapshot, ctypes.byref(record))
        while valid:
            threads += record[3] == os.getpid()
            valid = kernel.Thread32Next(snapshot, ctypes.byref(record))
    finally:
        kernel.CloseHandle(snapshot)
    return dict(ws=data[2], private=data[9], peak=data[1], threads=threads)


def median(values):
    return round(statistics.median(values), 3) if values else None


async def measure(root):
    from websockets.asyncio.server import serve
    from great_spotify import render
    from great_spotify.async_transport import serve_host
    from great_spotify.windows_media import WindowsMedia
    from great_spotify.windows_methods import VolumeMethods
    from great_spotify.windows_runtime import WindowsRuntime
    from great_spotify.runtime import load_manifest
    from great_spotify.visual_assets import AssetStore
    from scripts.windows_display_lab import dock, event, placement
    from test_windows_display import Level, picture
    from test_windows_media import Session, Native

    compose, encode, sizes, latency = [], [], [], []
    duplicates = 0
    png = render.png_bytes

    def timed_png(image):
        start = clock()
        data = png(image)
        encode.append(1000 * (clock() - start))
        return data

    class Engine(render.VisualEngine):
        def _compose(self, *args):
            start = clock()
            data = super()._compose(*args)
            compose.append(1000 * (clock() - start) - encode[-1])
            return data

    render.png_bytes = timed_png
    player = Session()
    player.props.Thumbnail = picture()
    native = Native(player)
    media = WindowsMedia(native)
    engine = Engine(AssetStore(root / "assets"))
    volume = VolumeMethods(lambda: Level(.8), lambda: Level(.3))
    runtime = WindowsRuntime(media, load_manifest(), None, visual=engine, volume=volume)
    art = runtime.artwork
    connected = asyncio.Event()
    last = {}
    arrivals = []
    host = None

    def factory(send):
        nonlocal host
        host = runtime.session(send)
        present = host.present_lcd

        def count(context, binding, data):
            nonlocal duplicates
            duplicates += binding.last_frame == data
            return present(context, binding, data)

        host.present_lcd = count
        return host

    async def receiver(ws):
        await ws.recv()
        connected.set()
        async for raw in ws:
            msg = json.loads(raw)
            if msg["event"] == "setImage":
                sizes.append(len(raw.encode()))
                last[msg["context"]] = clock()
                arrivals.append(last[msg["context"]])

    def post(message):
        host.receive(json.dumps(message).encode())

    def show(name, index=1, **settings):
        post(placement(name, name, index, **settings))

    def hide(name):
        post(event(name, name, "willDisappear"))

    def change(name, **visual):
        config = placement(name, name, visual=dict(schemaVersion=1, **visual))["payload"]["settings"]
        post(event(name, name, "didReceiveSettings", settings=config))

    async def scenario(name, setup, seconds=3, exercise=None):
        nonlocal duplicates
        sizes.clear()
        arrivals.clear()
        compose.clear()
        encode.clear()
        latency.clear()
        duplicates = 0
        hits, misses, decoded, reused = art.hits, art.misses, art.decoded, art.reused
        prior = engine._frames.cache_info()
        cpu = time.process_time()
        start = clock()
        setup()
        if exercise:
            await exercise()
        await asyncio.sleep(max(.15, seconds - (clock() - start)))
        elapsed = clock() - start
        cost = time.process_time() - cpu
        hits, misses = art.hits - hits, art.misses - misses
        current = engine._frames.cache_info()
        print(json.dumps(dict(frame_hits=current.hits - prior.hits if current.hits >= prior.hits else None,
              name=name, seconds=round(elapsed, 2), cpu=round(100 * cost / elapsed, 3),
              png=len(encode), sent=len(sizes), duplicates=duplicates, decoded=art.decoded - decoded, reused=art.reused - reused,
              hits=hits, misses=misses, cached=len(art._cache), compose=median(compose), encode=median(encode),
              bytes=median(sizes), first=round(1000 * (arrivals[0] - start), 2)
              if sizes and not exercise else None, median=median(latency),
              p95=round(sorted(latency)[int(.95 * (len(latency) - 1))], 3) if latency else None,
              **resources())), flush=True)

    def all_actions():
        for i, entry in enumerate(load_manifest()["Actions"], 1):
            name = entry["UUID"].split(".")[-1]
            if name not in ("widekey", "playpause"):
                show(name, i, volumeMethod="mixer" if name == "volumedown" else "internal",
                     visual=dict(schemaVersion=1, controls=dict(volumeMode="always", showBar=True)))

    def progress():
        change("playpause", showProgress=True)
        player.info.PlaybackStatus = 4
        player.emit("PlaybackInfo")

    def scroll():
        change("widekey", wideOverflow="scroll", wideScrollSpeed=62)
        player.props.Title = "Uma viagem pelas ilhas do oceano durante a manhã de verão"
        player.props.Thumbnail = picture(50)
        player.emit("MediaProperties")

    async def tracks():
        for n in range(100):
            player.props.Title = f"Ilha {n}"
            player.props.Thumbnail = picture(n, 480, 270)
            start = clock()
            player.emit("MediaProperties")
            while media.state.track.title != player.props.Title or art._jobs:
                if clock() - start > 3:
                    raise TimeoutError("Troca sem capa.")
                await asyncio.sleep(.002)
            await asyncio.sleep(.045)
            if last.get("playpause", 0) < start or not art._cache[media.state.track.art_url][1]:
                raise RuntimeError("Quadro ausente.")
            latency.append((last["playpause"] - start) * 1000)

    async def levels():
        for n in range(60):
            start = clock()
            volume.provider("internal").set((n + 1) / 100, n % 5 == 0)
            await asyncio.sleep(.06)
            if last["volumeup"] < start:
                raise RuntimeError("Quadro de volume ausente.")
            latency.append(1000 * (last["volumeup"] - start))

    def detach():
        native.sessions = ()
        native.emit("Sessions")
        volume.select(set())
        host._volume_changed()

    def idle():
        post(dict(event="deviceDidDisconnect", device="lab"))

    media.start()
    try:
        async with serve(receiver, "127.0.0.1", 0, compression=None) as server:
            task = asyncio.create_task(serve_host(server.sockets[0].getsockname()[1], "lab", factory))
            await asyncio.wait_for(connected.wait(), 5)
            post(dock())
            await asyncio.sleep(2)
            await scenario("empty", lambda: None)
            await scenario("play", lambda: show("playpause"))
            hide("playpause")
            await scenario("wide", lambda: show("widekey"))
            await scenario("both", lambda: show("playpause"))
            await scenario("all", all_actions)
            await scenario("progress", progress, 8)
            await scenario("scroll", scroll, 7)
            player.info.PlaybackStatus = 5
            player.emit("PlaybackInfo")
            await asyncio.sleep(.3)
            for batch in range(3):
                await scenario(f"tracks{batch + 1}", lambda: None, 0, tracks)
            await scenario("volume", lambda: None, 0, levels)
            await scenario("detached", detach)
            await scenario("idle", idle, 60)
            if host.progress_source or art._jobs or art._cache or native.sent:
                raise RuntimeError("Atividade inesperada.")
            server.close()
            await task
    finally:
        render.png_bytes = png
        await media.aclose()


if __name__ == "__main__":
    with apartment(), TemporaryDirectory() as folder:
        asyncio.run(measure(Path(folder)))
