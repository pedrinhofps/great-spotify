"""Prova interna. Renderiza dados sintéticos sem host ou OAuth. GSMTC em leitura só com --read-media."""
import time
START = time.perf_counter()

import json
import os
from pathlib import Path
import struct
import sys
import ctypes


def configure():
    if not getattr(sys, "frozen", False):
        root = Path(__file__).resolve().parents[1]
        sys.path.insert(0, str(next((root / "plugin").glob("*.sdPlugin"))))
        return
    base = Path(sys._MEIPASS)
    fonts = base / "fonts"
    if not (fonts / "NotoSans-Regular.ttf").is_file():
        raise FileNotFoundError("Fontes privadas ausentes.")
    # UCRT lê caminhos de fonte via API estreita. Resolver a grafia curta
    # se necessário e recusar fallback silencioso para outra família.
    if not str(fonts).isascii():
        short = ctypes.create_unicode_buffer(32768)
        size = ctypes.windll.kernel32.GetShortPathNameW(str(fonts), short, len(short))
        if not 0 < size < len(short) or not short.value.isascii():
            raise RuntimeError("O Fontconfig requer um caminho de fonte ASCII ou nome curto NTFS.")
        fonts = Path(short.value)
    os.environ["PANGOCAIRO_BACKEND"] = "fc"
    library = ctypes.CDLL(str(base / "libfontconfig-1.dll"))
    library.FcConfigCreate.restype = ctypes.c_void_p
    config = ctypes.c_void_p(library.FcConfigCreate())
    rules = (b'<fontconfig><match><test name="family"><string>Sans</string></test>'
             b'<edit name="family" mode="prepend"><string>Noto Sans</string></edit></match></fontconfig>')
    if not config or not library.FcConfigParseAndLoadFromMemory(config, rules, 1):
        raise RuntimeError("Configuração de fontes inválida.")
    for font in sorted(fonts.glob("*.ttf")):
        if not library.FcConfigAppFontAddFile(config, font.as_posix().encode("ascii")):
            raise RuntimeError("Fonte privada indisponível.")
    if not library.FcConfigSetCurrent(config):
        raise RuntimeError("Falha ao selecionar as fontes privadas.")


def frames(output):
    from great_spotify.appearance import Appearance, ACTION_SYMBOLS
    from great_spotify.control_visual import ControlVisual, sample_control
    from great_spotify.like_visual import example as like
    from great_spotify.playlist_visual import example as playlist
    from great_spotify.render import VisualEngine, Surface, VisualState, MusicState
    from great_spotify.now_playing import sample_cover, sample_frame, PLAY_DEFAULT
    from great_spotify.visual_assets import AssetStore, decode_image
    from great_spotify.wide import WideStyle, example, project

    engine = VisualEngine(AssetStore(output / "empty"))
    started = time.perf_counter()
    for key, state in (("playing", MusicState.PLAYING), ("paused", MusicState.PAUSED)):
        yield key, engine.frame(Surface.LCD, "play", PLAY_DEFAULT, music=sample_frame(PLAY_DEFAULT, state))
    for kind, choice in (("next", ""), ("previous", ""), ("volumeup", "low"), ("volumedown", "high"),
                         ("mute", "off"), ("shuffle", "on"), ("repeat", "one"), ("like", "on"),
                         ("playlist", "active")):
        raw = {"schemaVersion": 1, "controls": {"volumeMode": "always", "showBar": True,
               "showStep": True, "showStateText": True, "playlistName": True}}
        if kind == "volumedown":
            raw.update(backgroundMode="gradient", backgroundColor="#212c41", gradientColor="#3c2e42",
                       gradientAngle=45)
            raw["controls"].update(barColor="#f0b484", barWidth=11)
        style = Appearance.read(raw, playlist=kind == "playlist", like=kind == "like")
        options = ControlVisual.read(raw, kind)
        state, music = VisualState.READY, None
        if kind in ("like", "playlist"):
            make = like if kind == "like" else playlist
            state, music, control, _ = make(style, options, choice)
        else:
            step = {"volumeup": 3, "volumedown": 8}.get(kind)
            control = sample_control(kind, choice, options, step)
        yield kind, engine.frame(Surface.LCD, ACTION_SYMBOLS[kind], style, state, music, control)
    style = WideStyle.read(None)
    yield "widekey", engine.wide_frame(style, project(example("playing"), style, 0, sample_cover()))
    yield "render_ms", round((time.perf_counter() - started) * 1000, 2)
    if getattr(sys, "frozen", False):
        for name in ("test.jpg", "test.webp"):
            fixture = Path(sys._MEIPASS) / "codecs" / name
            if decode_image(fixture.read_bytes()).get_width() != 196:
                raise ValueError("Falha no codec " + name)
    # Além da composição, exercitar o loader real do GdkPixbuf.
    if decode_image((output / "playing.png").read_bytes()).get_width() != 196:
        raise ValueError("Falha no codec PNG.")


async def observe(output, integrated=False):
    import asyncio

    report = {}
    ready = asyncio.Event()
    started = time.perf_counter()

    def elapsed():
        return round((time.perf_counter() - started) * 1000, 2)

    def changed(state):
        if not media.available:
            return
        report.setdefault("discovery_ms", elapsed())
        if state.track.title or state.track.art_url:
            report.setdefault("properties_ms", elapsed())
            ready.set()

    from great_spotify.windows_native import media_runtime
    report["imports_ms"] = elapsed()
    async with media_runtime() as runtime:
        from great_spotify.visual_assets import decode_image
        report["setup_ms"] = elapsed()
        media = runtime.media
        unsubscribe = media.subscribe(changed)
        try:
            await asyncio.wait_for(ready.wait(), 6)
        except asyncio.TimeoutError:
            report["no_metadata"] = True
        report["players"] = len(media.players)
        if url := media.state.track.art_url:
            before = elapsed()
            data = await media.read_cover(url)
            report["cover_ms"] = round(elapsed() - before, 2)
            report["decoded"] = bool(data and decode_image(data).get_width())
        report["ready_ms"] = elapsed()
        # Somente descoberta, em perfil descartável. Sem comandos ou OAuth.
        runtime.volume.select({"mixer"})
        report["mixer_ms"] = elapsed()
        report["audio_outputs"] = len(runtime.volume.provider("mixer").native.managers)
        result = render(output)
        await asyncio.sleep(0)
        unsubscribe()
        if integrated:
            from windows_display_lab import integrated as run_host
            report["host"] = await run_host(runtime)
    result["media"] = report
    return result


def run(output, read_media=False, integrated=False, auth=False):
    output.mkdir(parents=True, exist_ok=False)
    try:
        configure()
        if auth:
            import windows_auth_lab
            measurement = windows_auth_lab.run(long=auth == "--auth-long")
            summary = render(output)
            summary["auth"] = measurement
        elif read_media:
            import asyncio
            summary = asyncio.run(observe(output, integrated))
        else:
            summary = render(output)
        (output / "results.json").write_text(json.dumps(summary, indent=2), encoding="utf8")
        return 0
    except Exception as exc:
        if not getattr(sys, "frozen", False):
            raise
        message = type(exc).__name__
        if read_media or auth:
            message += " " + str(getattr(exc, "errno", None))
        else:
            message += f": {exc}"
        (output / "error.txt").write_text(message, encoding="utf8")
        return 1


def render(output):
    start = time.perf_counter()
    result = {}
    for name, data in frames(output):
        if name == "render_ms":
            render_ms = data
            continue
        size = struct.unpack(">II", data[16:24])
        if not data.startswith(b"\x89PNG\r\n\x1a\n") or size != (452 if name == "widekey" else 196, 196):
            raise ValueError("Quadro inválido.")
        (output / (name + ".png")).write_bytes(data)
        result[name] = round((time.perf_counter() - start) * 1000, 2)
    from gi.repository import PangoCairo, Pango
    import cairo
    layout = PangoCairo.create_layout(cairo.Context(cairo.ImageSurface(cairo.FORMAT_ARGB32, 452, 196)))
    layout.set_font_description(Pango.FontDescription.from_string("Noto Sans Bold 22"))
    layout.set_text("Maré de estrelas")
    if layout.get_unknown_glyphs_count() or not 220 <= layout.get_pixel_size()[0] <= 260:
        raise ValueError("Falha na medição dos glifos de teste.")
    from great_spotify.render import ASSETS
    families = {family.get_name() for family in PangoCairo.FontMap.get_default().list_families()}
    if sys.platform == "win32" and not {"DejaVu Sans", "Noto Sans"} <= families:
        raise RuntimeError("Fontes indisponíveis.")
    summary = {"render_ms": render_ms, "cumulative_ms": result, "svg": len(list(ASSETS.glob("*.svg"))),
               "total_ms": round((time.perf_counter() - START) * 1000, 2)}
    return summary


if __name__ == "__main__":
    if len(sys.argv) < 2 or sys.argv[2:] not in ([], ["--read-media"], ["--integrated"], ["--auth"], ["--auth-long"]):
        sys.exit(2)
    sys.exit(run(Path(sys.argv[1]).resolve(), len(sys.argv) == 3, "--integrated" in sys.argv,
                 sys.argv[-1] if sys.argv[-1].startswith("--auth") else False))
