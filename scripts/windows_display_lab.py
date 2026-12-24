"""Host Taurilanzi simulado em loopback. Nenhuma imagem pessoal sai do processo."""
import asyncio
import base64
from contextlib import ExitStack
import json
import struct
import time

from great_spotify.async_transport import serve_host
from great_spotify.settings import ACTION_PREFIX
from great_spotify.visual_assets import png_bytes
from great_spotify.protocol import png_uri
from websockets.asyncio.server import serve


def dock(device="lab", name="Ulanzi D200X"):
    return dict(event="deviceDidConnect", device=device,
                deviceInfo=dict(name=name, type=0, size=dict(columns=5, rows=3)))


def event(action, context, kind="willAppear", *, device="lab", **payload):
    return dict(event=kind, context=context, action=ACTION_PREFIX + action, device=device, payload=payload)


def placement(action, context, index=1, device="lab", **settings):
    wide = action == "widekey"
    column, row = (3, 2) if wide else (index % 5, index // 5)
    version = 2 if action in ("widekey", "previous", "volumeup", "volumedown", "mute", "repeat", "playlist") else 1
    return event(action, context, device=device, settings={"schemaVersion": version, **settings},
                 coordinates=dict(column=column, row=row), controller="Keypad", width=452 if wide else 196,
                 height=196, isInMultiAction=False)


async def until(predicate, seconds=5):
    end = time.monotonic() + seconds
    while not predicate():
        if time.monotonic() > end:
            raise TimeoutError("Sem atualização visual no prazo.")
        await asyncio.sleep(.01)


async def integrated(runtime):
    from windows_synthetic import Fixture
    from great_spotify.now_playing import sample_cover
    from great_spotify.visual_assets import decode_image
    from great_spotify.mpris_state import PREFIX
    import cairo

    media = runtime.media
    report = {}
    received = {}
    done = asyncio.get_running_loop().create_future()

    async def host(ws):
        async def send(message):
            await ws.send(json.dumps(message))

        async def receive():
            async for line in ws:
                packet = json.loads(line)
                if packet["event"] == "setImage":
                    received[packet["context"]] = packet["payload"]["image"]
                elif packet["event"] == "sendToPropertyInspector":
                    preview = packet["payload"].get("visualPreview")
                    if preview:
                        received["preview"] = preview["image"]

        reader = None
        try:
            if json.loads(await ws.recv())["event"] != "registerPlugin":
                raise RuntimeError("Registro ausente.")
            reader = asyncio.create_task(receive())
            await send(dock())
            await send(placement("playpause", "square"))
            await send(placement("mute", "volume", 2, volumeMethod="mixer"))
            await until(lambda: "square" in received and "volume" in received)
            with ExitStack() as stack:
                aliases = ("firefox", "chrome", "edge", "vlc")
                browsers = [name for name in aliases if PREFIX + name in media.players]
                report["other_players"] = {}
                for alias in browsers:
                    await send(placement("widekey", "other", widePlayerMode="preferred", widePreferred=alias))
                    try:
                        await until(lambda: runtime.artwork.current(
                            media.display_state("preferred", alias, ()).track.art_url))
                    except TimeoutError:
                        report["other_players"][alias] = False
                    else:
                        report["other_players"][alias] = True
                    await send(event("widekey", "other", "willDisappear"))
                fixture = Fixture(stack)
                # Só selecionar a origem do marcador da própria fixture.
                watch = media.observe_players(lambda: None)
                stack.callback(watch)

                def own():
                    return [p for p in media._registry.values()
                            if p.snapshot.track.title.startswith(fixture.marker)]

                await until(lambda: len(own()) == 1)
                player, = own()
                options = dict(widePlayerMode="preferred", widePreferred=player.name.removeprefix(PREFIX))
                await send(placement("widekey", "wide", **options))
                await until(lambda: "wide" in received)
                for width, height, duration, position in ((196, 196, 210, 15), (320, 180, 95, 45)):
                    image = cairo.ImageSurface(cairo.FORMAT_ARGB32, width, height)
                    cr = cairo.Context(image)
                    cr.scale(width / 260, height / 196)
                    cr.set_source_surface(sample_cover().surface)
                    cr.paint()
                    old = received["wide"]
                    started = time.monotonic()
                    await fixture.publish(png_bytes(image), duration, position)

                    def ready():
                        state = media.display_state("preferred", options["widePreferred"], ())
                        art = runtime.artwork.current(state.track.art_url)
                        return (state.track.title == fixture.marker + str(fixture.index)
                                and art and art.surface.get_width() == width
                                and state.track.duration_us == duration * 1_000_000
                                and received["wide"] != old)

                    await until(ready)
                    from great_spotify.wide import DEFAULT_STYLE, project
                    state = player.snapshot
                    art = runtime.artwork.current(state.track.art_url)
                    frame = project(state, DEFAULT_STYLE, time.monotonic(), art)
                    expected = png_uri(runtime.visual.wide_frame(DEFAULT_STYLE, frame))
                    await until(lambda: received["wide"] == expected)
                    await send(event("widekey", "wide", "propertyInspectorDidAppear"))
                    received.pop("preview", None)
                    await send(event("widekey", "wide", "sendToPlugin", command="visual-preview",
                                     request=1, state="actual", wide=options))
                    await until(lambda: received.get("preview") == received["wide"])
                    report[str(width) + "_through_preview_ms"] = round((time.monotonic() - started) * 1000, 2)
                    data = base64.b64decode(received["wide"].split(",")[1], validate=True)
                    if struct.unpack(">II", data[16:24]) != (452, 196) or not decode_image(data):
                        raise ValueError("Imagem Wide inválida.")
                await send(event("widekey", "wide", "propertyInspectorDidDisappear"))
                await send(event("widekey", "wide", "willDisappear"))
            await until(lambda: player not in media._registry.values())
            report["removed"] = True
            report["decoded"] = runtime.artwork.decoded
            report["mixer"] = bool(runtime.volume.provider("mixer").native.managers)
            done.set_result(report)
        except Exception as exc:
            done.set_exception(exc)
        finally:
            if reader:
                reader.cancel()
                await asyncio.gather(reader, return_exceptions=True)

    async with serve(host, "127.0.0.1", 0, compression=None) as server:
        await serve_host(server.sockets[0].getsockname()[1], "lab", runtime.session, retries=0)
    return await done
