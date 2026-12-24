"""Renderização de quadros de base, independente de I/O e do player."""

import math
from dataclasses import dataclass, replace
from enum import Enum
from functools import lru_cache
from pathlib import Path
from io import BytesIO

import cairo
import gi

gi.require_version("Pango", "1.0")
gi.require_version("PangoCairo", "1.0")
gi.require_foreign("cairo")
from gi.repository import Pango, PangoCairo

from .appearance import Appearance, BACKGROUNDS, ImageLayer
from .services import ArtworkImage
from .control_visual import ControlFrame, Feedback
from .visual_assets import AssetStore, png_bytes, svg_surface

from .mpris_state import Playback
from .wide import HEIGHT, ORDER_DEFAULTS, TEXT_DEFAULTS, WIDTH, WideFrame, WideStyle


class Surface(Enum):
    LCD = (196, 196)
    WIDE_KEY = (WIDTH, HEIGHT)


def render(surface: Surface, title: str, detail: str) -> bytes:
    """Compor um PNG opaco na geometria LCD explicitamente selecionada."""
    width, height = surface.value
    image = cairo.ImageSurface(cairo.FORMAT_RGB24, width, height)
    context = cairo.Context(image)
    context.set_source_rgb(16 / 255, 21 / 255, 28 / 255)
    context.paint()

    layout = PangoCairo.create_layout(context)
    layout.set_width((width - 32) * Pango.SCALE)
    layout.set_ellipsize(Pango.EllipsizeMode.END)
    layout.set_single_paragraph_mode(True)
    for y, text, font, color in (
        (height / 2 - 26, title, "Sans Bold 16", (0.94, 0.95, 0.97)),
        (height / 2 + 8, detail, "Sans 11", (0.74, 0.75, 0.80)),
    ):
        layout.set_font_description(Pango.FontDescription.from_string(font))
        layout.set_text(text.replace("\x00", "")[:1024], -1)
        context.move_to(16, y)
        context.set_source_rgb(*color)
        PangoCairo.show_layout(context, layout)

    output = BytesIO()
    image.write_to_png(output)
    return output.getvalue()


class VisualState(Enum):
    READY = ""
    UNAVAILABLE = "Spotify indisponível"
    UNSUPPORTED = "Ação não suportada"


class MusicState(Enum):
    PLAYING = "Reproduzindo"
    PAUSED = "Pausado"
    STOPPED = "Parado"
    EMPTY = "Sem música"
    UNAVAILABLE = "Spotify indisponível"


PROGRESS_STEPS = 172  # Largura útil da barra quadrada em pixels.


@dataclass(frozen=True)
class NowPlayingFrame:
    state: MusicState
    title: str = ""
    artist: str = ""
    progress: int | None = None
    cover: ArtworkImage | None = None


SYMBOLS = ("play", "pause", "next", "previous", "volumeup", "volumedown",
           "mute", "shuffle", "shuffle-off", "repeat", "like", "playlist", "sound", "repeat-off", "repeat-one",
           "like-add", "like-saved", "like-plus", "like-check", "like-outline", "like-error")
ASSETS = Path(__file__).resolve().parent.parent / "assets"


def _rgb(value: str) -> tuple[float, float, float]:
    return tuple(int(value[index:index + 2], 16) / 255 for index in (1, 3, 5))


def _round_path(cr: cairo.Context, width: float, height: float, radius: float, inset: float = 0) -> None:
    radius = min((width - 2 * inset) / 2, (height - 2 * inset) / 2, radius)
    cr.new_sub_path()
    if radius <= 0:
        cr.rectangle(inset, inset, width - 2 * inset, height - 2 * inset)
        return
    near, far_x, far_y = inset + radius, width - inset - radius, height - inset - radius
    for x, y, start in ((far_x, near, -90), (far_x, far_y, 0), (near, far_y, 90), (near, near, 180)):
        cr.arc(x, y, radius, math.radians(start), math.radians(start + 90))
    cr.close_path()


def _clip_round(cr: cairo.Context, width: int, height: int, radius: int) -> None:
    # Contorno adaptado de nowplaying/visual.py (MPRIS Now Playing, MIT).
    _round_path(cr, width, height, radius)
    cr.clip()


def _paint_background(cr: cairo.Context, width: int, height: int, style: Appearance) -> None:
    if style.background_mode == "transparent":
        return
    if style.background_mode == "gradient":
        angle = math.radians(style.gradient_angle)
        dx, dy = math.cos(angle), math.sin(angle)
        reach = (abs(width * dx) + abs(height * dy)) / 2
        x, y = width / 2, height / 2
        gradient = cairo.LinearGradient(x - reach * dx, y - reach * dy, x + reach * dx, y + reach * dy)
        gradient.add_color_stop_rgb(0, *_rgb(style.background_color))
        gradient.add_color_stop_rgb(1, *_rgb(style.gradient_color))
        cr.set_source(gradient)
    else:
        cr.set_source_rgb(*_rgb(style.background_color))
    cr.paint()


def _paint_art(cr: cairo.Context, image: cairo.ImageSurface, layer: ImageLayer,
               x: float, y: float, width: float, height: float, opacity: float = 1) -> None:
    sw, sh = image.get_width(), image.get_height()
    scale = (max if layer.crop else min)(width / sw, height / sh) * layer.scale / 100
    cr.save()
    cr.rectangle(x, y, width, height)
    cr.clip()
    cr.translate(x + (width - sw * scale) / 2 + layer.x * width / 100,
                 y + (height - sh * scale) / 2 + layer.y * height / 100)
    cr.scale(scale, scale)
    cr.rectangle(0, 0, sw, sh)
    cr.clip()
    cr.set_source_surface(image)
    pattern = cr.get_source()
    pattern.set_extend(cairo.EXTEND_PAD)
    pattern.set_filter(cairo.FILTER_BILINEAR)
    cr.paint_with_alpha(layer.opacity / 100 * opacity)
    cr.restore()


def _text_layout(cr, text, family, size, bold):
    layout = PangoCairo.create_layout(cr)
    description = Pango.FontDescription()
    description.set_family(family)
    description.set_absolute_size(size * Pango.SCALE)
    if bold:
        description.set_weight(Pango.Weight.BOLD)
    layout.set_font_description(description)
    layout.set_single_paragraph_mode(True)
    layout.set_text(text, -1)
    return layout


def _fit_text(layout, width, alignment):
    layout.set_width(width * Pango.SCALE)
    layout.set_ellipsize(Pango.EllipsizeMode.END)
    layout.set_alignment({"left": Pango.Alignment.LEFT, "center": Pango.Alignment.CENTER,
                          "right": Pango.Alignment.RIGHT}[alignment])


def draw_text(cr: cairo.Context, text: str, x: int, y: int, width: int,
              family: str, size: int, color: str, *, alignment: str = "left", bold: bool = False) -> None:
    layout = _text_layout(cr, text, family, size, bold)
    _fit_text(layout, width, alignment)
    cr.set_source_rgb(*_rgb(color))
    cr.move_to(x, y)
    PangoCairo.show_layout(cr, layout)


def _compose_background(cr: cairo.Context, width: int, height: int, style: Appearance,
                        background: cairo.ImageSurface | None, artwork_darken: int = 0) -> None:
    adjusted = style.background_darken or style.background_opacity != 100
    if adjusted:
        cr.push_group()
    _paint_background(cr, width, height, style)
    if background is not None:
        if artwork_darken:
            cr.push_group()
        _paint_art(cr, background, style.background, 0, 0, width, height)
        if artwork_darken:
            cr.save()
            cr.set_operator(cairo.OPERATOR_ATOP)
            cr.set_source_rgba(0, 0, 0, artwork_darken / 100)
            cr.paint()
            cr.restore()
            cr.pop_group_to_source()
            cr.paint()
    if style.background_darken:
        cr.save()
        cr.set_operator(cairo.OPERATOR_ATOP)
        cr.set_source_rgba(0, 0, 0, style.background_darken / 100)
        cr.paint()
        cr.restore()
    if adjusted:
        cr.pop_group_to_source()
        cr.paint_with_alpha(style.background_opacity / 100)


@lru_cache(maxsize=len(SYMBOLS))
def _symbol_mask(symbol: str) -> cairo.ImageSurface:
    if symbol not in SYMBOLS:
        raise ValueError("Símbolo desconhecido.")
    return svg_surface((ASSETS / f"{symbol}.svg").read_bytes(), 196, 196)


def _draw_symbol(cr: cairo.Context, symbol: str, style: Appearance, layer: ImageLayer,
                 image: cairo.ImageSurface | None, x: float, y: float, size: float, opacity: float = 1) -> None:
    cr.save()
    cr.translate(x + size / 2, y + size / 2)
    if style.symbol_rotation:
        cr.rotate(math.radians(style.symbol_rotation))
    cr.translate(-size / 2, -size / 2)
    if image is not None:
        _paint_art(cr, image, layer, 0, 0, size, size, opacity)
    else:
        cr.scale(size / 196, size / 196)
        cr.set_source_rgba(*_rgb(style.symbol_color), opacity)
        cr.mask_surface(_symbol_mask(symbol))
    cr.restore()


def _aligned_x(style: Appearance, width: int, size: float) -> float:
    return {"left": 8, "center": (width - size) / 2, "right": width - size - 8}[style.symbol_align]


def _play_lines(style: Appearance, current: NowPlayingFrame) -> list[tuple[str, int, bool]]:
    options = style.play
    lines = []
    if options.show_title and current.title:
        lines.append((current.title, style.text_size, True))
    if options.show_artist and current.artist:
        lines.append((current.artist, max(8, style.text_size - 4), False))
    if style.text_visible and style.text:
        lines.append((style.text, style.text_size, False))
    if current.state in (MusicState.EMPTY, MusicState.UNAVAILABLE, MusicState.STOPPED):
        lines.append((current.state.value, min(16, style.text_size), False))
    return lines


def _scrim(cr: cairo.Context, width: int, height: int, start: int) -> None:
    gradient = cairo.LinearGradient(0, start, 0, height)
    gradient.add_color_stop_rgba(0, 0, 0, 0, 0)
    gradient.add_color_stop_rgba(1, 0, 0, 0, .72)
    cr.set_source(gradient)
    cr.rectangle(0, start, width, height - start)
    cr.fill()


def _play_backdrop(cr: cairo.Context, width: int, height: int, style: Appearance,
                   current: NowPlayingFrame, assets: AssetStore) -> None:
    options = style.play
    own = assets.get(style.no_music.asset) if current.state is MusicState.EMPTY else None
    if own is not None:
        _compose_background(cr, width, height, replace(style, background=style.no_music), own)
    elif style.background_mode == "cover" and current.cover is not None:
        darken = options.pause_darken if options.dim_paused and current.state is MusicState.PAUSED else 0
        _compose_background(cr, width, height,
                            replace(style, background=ImageLayer(crop=options.cover_crop)), current.cover.surface, darken)
    else:
        legacy = style.background_mode in BACKGROUNDS and not options.separate_background
        image = assets.get(style.background.asset) if legacy or style.background_mode == "image" else None
        _compose_background(cr, width, height, style, image)


def _play_progress(cr, width, height, color, progress):
    cr.set_source_rgba(*_rgb(color), .28)
    cr.rectangle(12, height - 9, width - 24, 3)
    cr.fill()
    cr.set_source_rgb(*_rgb(color))
    cr.rectangle(12, height - 9, (width - 24) * progress / PROGRESS_STEPS, 3)
    cr.fill()


def _play_details(cr: cairo.Context, width: int, height: int, style: Appearance, current: NowPlayingFrame,
                  assets: AssetStore) -> None:
    options = style.play
    lines = _play_lines(style, current)
    progress = current.progress if options.show_progress else None
    edge = 13 if progress is not None else 9
    # Reserva espaço para o símbolo mesmo com fonte grande e várias linhas.
    line_limit = 29 if len(lines) > 1 else 40
    lines = [(text, min(size, line_limit), bold) for text, size, bold in lines]
    text_height = sum(size + 3 for _, size, _ in lines)
    y_text = height - edge - text_height - (6 if progress is not None else 0)
    if (lines or progress is not None) and current.cover and style.background_mode == "cover":
        _scrim(cr, width, height, max(0, y_text - 24))

    if options.show_icon:
        icon = "pause" if current.state is MusicState.PLAYING else "play"
        layer = style.unavailable if current.state is MusicState.UNAVAILABLE and style.unavailable.asset else style.symbol
        symbol_area = height if style.background_mode == "cover" and current.cover else y_text
        size = min(style.symbol_size, max(16, symbol_area - 12))
        x = _aligned_x(style, width, size) + width * style.symbol_x / 100
        y = (symbol_area - size) / 2 + height * style.symbol_y / 100
        _draw_symbol(cr, icon, style, layer, assets.get(layer.asset), x, y, size, style.symbol_opacity / 100)

    for text, size, bold in lines:
        x = 10 + round(width * style.text_x / 100)
        y = y_text + round(height * style.text_y / 100)
        draw_text(cr, text, x, y, width - 20, style.font, size, style.text_color,
                  alignment=style.text_align, bold=bold)
        y_text += size + 3
    if progress is not None:
        _play_progress(cr, width, height, style.text_color, progress)


FEEDBACK_COLORS = {"error": "#ff9d94", "neutral": "#e1c990"}


def _status_overlay(cr: cairo.Context, width: int, height: int, control: ControlFrame) -> None:
    if control.glow:
        x, y = width / 2, height / 2
        gradient = cairo.RadialGradient(x, y, 0, x, y, min(width, height) / 2)
        gradient.add_color_stop_rgba(0, *_rgb(control.glow), .36)
        gradient.add_color_stop_rgba(1, *_rgb(control.glow), 0)
        cr.set_source(gradient)
        cr.paint()

    if control.light:
        active, color, size, x, y = control.light
        radius = size / 2
        cr.set_source_rgba(*_rgb(color), 1 if active else .25)
        cr.arc(radius + (width - size) * x / 100, radius + (height - size) * y / 100, radius, 0, 2 * math.pi)
        cr.fill()


def _volume_bar(cr: cairo.Context, width: int, bottom: int, bar: tuple[int, str, int]) -> None:
    length, color, thickness = bar
    cr.set_source_rgba(*_rgb(color), .23)
    cr.rectangle(12, bottom - thickness, width - 24, thickness)
    cr.fill()
    cr.set_source_rgb(*_rgb(color))
    cr.rectangle(12, bottom - thickness, (width - 24) * length / 172, thickness)
    cr.fill()


def _feedback_ring(cr: cairo.Context, width: int, height: int, radius: int, feedback: Feedback) -> None:
    if not (feedback.tone or feedback.pulse or feedback.burst):
        return
    # O brilho de Curtir é a animação configurável do estado confirmado.
    shade = FEEDBACK_COLORS.get(feedback.tone, "#9adbd4" if feedback.burst else "#f0f2f5")
    cr.save()
    cr.translate(3, 3)
    radius = max(0, radius - 3)
    cr.set_source_rgba(*_rgb(shade), max(feedback.pulse / 100, feedback.burst / 100, .55 if feedback.tone else 0))
    _round_path(cr, width - 6, height - 6, radius)
    _round_path(cr, width - 6, height - 6, max(0, radius - 4), 4 + feedback.burst / 16)
    cr.set_fill_rule(cairo.FILL_RULE_EVEN_ODD)
    cr.fill()
    cr.restore()


def _wide_cover(cr, frame, style, geometry, accent):
    # Disco adaptado de nowplaying/visual.py (MPRIS Now Playing, MIT).
    x, y, size = geometry
    cr.save()
    cr.translate(x, y)
    intact = frame.cover is not None and frame.cover.intact
    _clip_round(cr, size, size, 0 if intact else style.cover_radius)
    cr.set_source_rgb(*_rgb("#243438"))
    cr.paint()
    if frame.cover is not None:
        layer = ImageLayer(crop="cropCover" in style.flags and not intact)
        _paint_art(cr, frame.cover.surface, layer, 0, 0, size, size)
        if frame.state is Playback.PAUSED and "dimCover" in style.flags and not intact:
            cr.set_source_rgba(0, 0, 0, style.dim / 100)
            cr.paint()
    else:
        cr.translate(size / 2, size / 2)
        cr.set_source_rgba(.65, .85, .83, .15)
        cr.set_line_width(1.5)
        for radius in (.43, .35, .27):
            cr.arc(0, 0, size * radius, 0, math.tau)
            cr.stroke()
        cr.set_source_rgb(*_rgb(accent))
        cr.arc(0, 0, size * .15, 0, math.tau)
        cr.fill()
        cr.set_source_rgb(*_rgb("#243438"))
        cr.arc(0, 0, size * .037, 0, math.tau)
        cr.fill()
    cr.restore()


def _wide_clock(value: int) -> str:
    minutes, seconds = divmod(value, 60)
    hours, minutes = divmod(minutes, 60)
    return f"{hours}:{minutes:02}:{seconds:02}" if hours else f"{minutes}:{seconds:02}"


def _wide_rect(cr, x, y, width, height, color):
    cr.save()
    cr.translate(x, y)
    _round_path(cr, width, height, height / 2)
    cr.set_source_rgb(*_rgb(color))
    cr.fill()
    cr.restore()


def _sample_art(surface, width, height):
    sample = cairo.ImageSurface(cairo.FORMAT_ARGB32, width, height)
    _paint_art(cairo.Context(sample), surface, ImageLayer(crop=True), 0, 0, width, height)
    sample.flush()
    return sample


@lru_cache(maxsize=8)
def _cover_accent(surface):
    from colorsys import rgb_to_hls, hls_to_rgb
    from collections import Counter

    sample = _sample_art(surface, 20, 20)
    data = memoryview(sample.get_data()).cast("I")
    buckets = Counter()
    for pixel in data:
        if pixel >> 24 < 224:
            continue
        red, green, blue = (pixel >> 16) & 255, (pixel >> 8) & 255, pixel & 255
        hue, light, saturation = rgb_to_hls(red / 255, green / 255, blue / 255)
        if saturation >= .28 and .14 < light < .89:
            buckets[round(hue * 24) % 24] += saturation
    if not buckets:
        return None
    hue, _ = buckets.most_common(1)[0]
    return "#" + "".join(f"{round(channel * 255):02x}" for channel in hls_to_rgb(hue / 24, .74, .76))


def _box_blur(data, length, lines, step, pitch, radius):
    result = bytearray(len(data))
    window = 2 * radius + 1
    for line in range(lines):
        base = line * pitch
        for channel in range(4):
            start = base + channel
            total = (radius + 1) * data[start]
            total += sum(data[start + min(point, length - 1) * step] for point in range(1, radius + 1))
            for point in range(length):
                result[start + point * step] = total // window
                entering = min(length - 1, point + radius + 1)
                leaving = max(0, point - radius)
                total += data[start + entering * step] - data[start + leaving * step]
    return result


@lru_cache(maxsize=8)
def _blurred_cover(surface, strength):
    width, height = 76, 33
    sample = _sample_art(surface, width, height)
    stride = sample.get_stride()
    radius = max(1, round(strength * .11))
    rows = _box_blur(sample.get_data(), width, height, 4, stride, radius)
    columns = _box_blur(rows, height, width, stride, 4, radius)
    sample.get_data()[:] = columns
    sample.mark_dirty()
    return sample


def _wide_rows(frame, flags, custom):
    rows = {
        "Playback": [("Playback", "Ⅱ  PAUSADO" if frame.state is Playback.PAUSED else "▶  TOCANDO")]
        if "showPlayback" in flags else [],
        "Title": [("Title", frame.title)] if frame.title else [],
        "Artist": [("Artist", frame.artist)] if frame.artist else [],
        "Album": [("Album", frame.album)] if frame.album else [],
        "Custom": [("Custom", custom)] if custom else [],
        "Indicators": list(frame.indicators),
        "Times": [(key, prefix + _wide_clock(value)) for key, value, prefix in (
            ("Elapsed", frame.elapsed, ""), ("Remaining", frame.remaining, "−"), ("Duration", frame.duration, ""),
        ) if value is not None],
    }
    if frame.progress is not None:
        rows["Progress"] = []
    return rows


def _wide_layout(cr, style, frame, width, height, accent):
    rows = _wide_rows(frame, style.flags, style.text)
    sizes = dict(zip(TEXT_DEFAULTS, style.typography))
    ranks = dict(zip(ORDER_DEFAULTS, style.order))
    ordered = sorted((key for key in ORDER_DEFAULTS if rows.get(key) or key == "Progress" and key in rows),
                     key=ranks.get)
    spacing = min(8, style.gap // 4)
    if not ordered:
        return [], 0, 0
    for scale in (1, .9, .8, .7, .6, .5, .4, .3, .2):
        measured = []
        for key in ordered:
            if key == "Progress":
                measured.append((key, max(1, round(style.bar_width * scale)), []))
                continue
            columns = rows[key]
            # Colunas independentes deixam os tempos e indicadores visíveis lado a lado.
            available = width // len(columns)
            cells = []
            for field, value in columns:
                size, color = sizes[field]
                layout = _text_layout(cr, value, style.font, max(8, round(size * scale)), field in ("Title", "Playback"))
                if key == "Indicators":
                    while layout.get_pixel_size()[0] > available - 4 and layout.get_font_description().get_size() > 8 * Pango.SCALE:
                        font = layout.get_font_description().copy()
                        font.set_absolute_size(font.get_size() - Pango.SCALE)
                        layout.set_font_description(font)
                cells.append((field, layout, color or accent))
            measured.append((key, max(layout.get_pixel_size()[1] for _, layout, _ in cells), cells))
        total = sum(row_height for _, row_height, _ in measured)
        if total <= height and (total + spacing * (len(measured) - 1) <= height or scale == .2):
            break
    gap = min(spacing, max(0, height - total) // max(1, len(measured) - 1))
    return measured, total + gap * (len(measured) - 1), gap


def _wide_area(style):
    cover, (x, width) = style.geometry()
    top = style.margin
    if style.cover_stacked:
        top += cover[2] + min(4, style.gap)
    return x, top, width, HEIGHT - style.margin - top


@lru_cache(maxsize=32)
def _scroll_distance(style, title, artist, album, state, times, progress, indicators):
    # Os valores de tempos e indicadores não alteram a altura das linhas.
    frame = WideFrame(state, True, title, artist, album, progress, *times, indicators=indicators)
    _, _, width, height = _wide_area(style)
    cr = cairo.Context(cairo.ImageSurface(cairo.FORMAT_ARGB32, 1, 1))
    rows, _, _ = _wide_layout(cr, style, frame, width, height, style.accent)
    return next((max(0, cells[0][1].get_pixel_size()[0] - width)
                 for key, _, cells in rows if key == "Title"), 0)


def wide_scroll_distance(style, frame):
    if not (frame.active and frame.title and style.overflow == "scroll"):
        return 0
    times = tuple(None if value is None else 0 for value in (frame.elapsed, frame.duration, frame.remaining))
    return _scroll_distance(style, frame.title, frame.artist, frame.album, frame.state, times,
                            0 if frame.progress is not None else None, frame.indicators)


def _wide_cell(cr, layout, x, y, width, height, color, alignment, overflow, scroll):
    actual = layout.get_pixel_size()[0]
    cr.save()
    cr.rectangle(x, y, width, height)
    cr.clip()
    if overflow == "ellipsis":
        _fit_text(layout, width, alignment)
    elif actual <= width:
        x += {"left": 0, "center": (width - actual) // 2, "right": width - actual}[alignment]
    elif overflow == "scroll":
        x -= min(scroll, actual - width)
    cr.move_to(x, y)
    cr.set_source_rgb(*_rgb(color))
    PangoCairo.show_layout(cr, layout)
    cr.restore()


def _wide_content(cr, style: WideStyle, frame: WideFrame, assets) -> None:
    theme, flags = style.base, style.flags
    permissive = frame.cover is not None and not frame.cover.intact
    accent = (_cover_accent(frame.cover.surface) if permissive and "autoAccent" in flags else None) or style.accent
    artwork = None
    if theme.background_mode == "image":
        artwork = assets.get(theme.background.asset)
    elif theme.background_mode in ("cover", "blur") and permissive:
        artwork = frame.cover.surface
        if theme.background_mode == "blur" and style.blur:
            artwork = _blurred_cover(artwork, style.blur)
        theme = replace(theme, background=ImageLayer(crop=True))
    _compose_background(cr, WIDTH, HEIGHT, theme, artwork)

    x, top, width, height = _wide_area(style)
    cover, _ = style.geometry()
    if not frame.active:
        unavailable = frame.state is Playback.UNAVAILABLE
        layer = theme.unavailable if unavailable else theme.no_music
        image = assets.get(layer.asset)
        if image is not None:
            _paint_art(cr, image, layer, 0, 0, WIDTH, HEIGHT)
        elif ("showError" if unavailable else "showIdle") in flags:
            if cover[2]:
                _wide_cover(cr, frame, style, cover, accent)
            headline = "Reprodução parada" if frame.stopped_with_media else "Nenhuma mídia"
            draw_text(cr, "Player indisponível" if unavailable else headline,
                      x, top + (height - 58) // 2, width, style.font, 24, "#f3f7f6",
                      alignment=style.alignment, bold=True)
            draw_text(cr, "Aguardando conexão" if unavailable else "Aguardando reprodução",
                      x, top + (height - 58) // 2 + 33, width, style.font, 18, "#bac8c9",
                      alignment=style.alignment)
        return
    if cover[2]:
        _wide_cover(cr, frame, style, cover, accent)
    rows, total, gap = _wide_layout(cr, style, frame, width, height, accent)
    y = top + max(0, (height - total) // 2)
    cr.save()
    cr.rectangle(x, top, width, height)
    cr.clip()
    if frame.opacity < 8:
        cr.push_group()
    for key, row_height, cells in rows:
        if key == "Progress":
            _wide_rect(cr, x, y, width, row_height, "#384649")
            if frame.progress:
                _wide_rect(cr, x, y, frame.progress, row_height, style.bar_color or accent)
        else:
            column = width // len(cells)
            for index, (field, layout, color) in enumerate(cells):
                align = style.alignment
                if key == "Times":
                    align = {"Elapsed": "left", "Remaining": "center", "Duration": "right"}[field]
                _wide_cell(cr, layout, x + column * index, y, column, row_height, color, align,
                           style.overflow if field == "Title" else "ellipsis", frame.scroll)
        y += row_height + gap
    if frame.opacity < 8:
        cr.pop_group_to_source()
        cr.paint_with_alpha(frame.opacity / 8)
    cr.restore()


class VisualEngine:
    """Compartilha quadros idênticos e imagens decodificadas entre instâncias."""

    def __init__(self, assets: AssetStore) -> None:
        self.assets = assets
        self._frames = lru_cache(maxsize=32)(self._compose)

    def wide_frame(self, style: WideStyle, frame: WideFrame, embedded=None) -> bytes:
        if embedded:
            return self.preview_with_assets(Surface.WIDE_KEY, "", style, VisualState.READY, frame, None, embedded)
        return self.frame(Surface.WIDE_KEY, "", style, music=frame)

    def import_image(self, data: bytes) -> str:
        asset = self.assets.import_image(data)
        self.invalidate_assets()
        return asset

    def clear_media(self):
        """Liberar também as referências de arte nas chaves de composição."""
        self._frames.cache_clear()
        _cover_accent.cache_clear()
        _blurred_cover.cache_clear()
        _scroll_distance.cache_clear()

    def invalidate_assets(self):
        self._frames.cache_clear()

    def frame(self, surface: Surface, symbol: str, style: Appearance | WideStyle,
              state: VisualState = VisualState.READY, music: NowPlayingFrame | WideFrame | None = None,
              control: ControlFrame | None = None) -> bytes:
        return self._frames(surface, symbol, style, state, music, control)

    def preview_with_assets(self, surface, symbol, style, state, music, control, embedded):
        from types import SimpleNamespace

        pending = {asset: self.assets.validate_png(asset, png) for asset, png in embedded.items()}
        lookup = SimpleNamespace(get=lambda asset: pending.get(asset) or self.assets.get(asset))
        return self._compose(surface, symbol, style, state, music, control, lookup)

    def _compose(self, surface: Surface, symbol: str, style: Appearance | WideStyle, state: VisualState,
                 music: NowPlayingFrame | WideFrame | None, control: ControlFrame | None, assets=None) -> bytes:
        assets = assets if assets is not None else self.assets
        width, height = surface.value
        image = cairo.ImageSurface(cairo.FORMAT_ARGB32, width, height)
        cr = cairo.Context(image)
        if isinstance(style, WideStyle):
            radius = min(style.base.radius, style.margin) if (
                music.cover is not None and music.cover.intact and style.thumbnail
            ) else style.base.radius
            _clip_round(cr, width, height, radius)
            _wide_content(cr, style, music, assets)
            return png_bytes(image)
        playlist_cover = (control is not None and control.playlist and style.background_mode == "cover"
                          and music is not None and music.cover is not None)
        if music is not None and style.play is not None:
            _clip_round(cr, width, height, style.radius)
            _play_backdrop(cr, width, height, style, music, assets)
            _play_details(cr, width, height, style, music, assets)
            return png_bytes(image)
        if not (playlist_cover and music.cover.intact):
            _clip_round(cr, width, height, style.radius)
        group = control is not None and control.opacity != 100
        if group:
            cr.push_group()
        intact = None
        background = assets.get(style.background.asset)
        darken = 0
        if control is not None and control.like:
            if music.state is MusicState.EMPTY and (own := assets.get(style.no_music.asset)) is not None:
                style, background = replace(style, background=style.no_music), own
            elif style.background_mode != "image":
                background = None
                if style.background_mode == "cover" and music.cover is not None:
                    if music.cover.intact:
                        intact = music.cover.surface
                    else:
                        style = replace(style, background=ImageLayer(crop=control.cover_crop))
                        background, darken = music.cover.surface, control.cover_darken
        _compose_background(cr, width, height, style, background, darken)
        if control is not None:
            if not (playlist_cover and intact is not None):
                _status_overlay(cr, width, height, control)
            symbol = control.symbol or symbol
            if control.color:
                style = replace(style, symbol_color=control.color)

        text = (control.state_label if control is not None else "") or state.value or (
            style.text if style.text_visible else "")
        state_layer = {VisualState.UNAVAILABLE: style.unavailable,
                       VisualState.UNSUPPORTED: style.unsupported}.get(state, style.symbol)
        if control is not None and control.image.asset and assets.get(control.image.asset) is not None:
            state_layer = control.image
        replacement = assets.get(state_layer.asset)
        if replacement is None and state_layer is not style.symbol:
            state_layer = style.symbol
            replacement = assets.get(state_layer.asset)

        lines = ((text,) if text else ()) + (control.lines if control is not None else ())
        feedback = control.feedback if control is not None else Feedback()
        show_symbol = control is None or control.show_symbol or replacement is not None
        if playlist_cover and not (show_symbol or lines or control.light or control.glow or feedback.label):
            if intact is not None:
                _paint_art(cr, intact, ImageLayer(), 0, 0, width, height)
            return png_bytes(image)
        bar = control.bar if control is not None else None
        configured_size = (control.text_size if control else 0) or style.text_size
        text_size = min(configured_size, 13 if intact is not None else 25) if len(lines) > 1 else configured_size
        if intact is not None:
            text_size = min(text_size, 15)
        text_color = (control.text_color if control else "") or style.text_color
        footer = (bar[2] + 6 if bar is not None else 0) + (19 if feedback.label else 0)
        text_area = (11 + len(lines) * (text_size + 3) if lines else 0) + footer
        size = min(style.symbol_size, height - text_area - 16)
        x = _aligned_x(style, width, size) + width * style.symbol_x / 100
        y = (height - size - text_area) / 2 + height * style.symbol_y / 100
        opacity = style.symbol_opacity / 100
        if replacement is None and state.value:
            opacity *= .55
        if intact is not None:
            pad = 0 if playlist_cover else max(12, round(style.radius * .31))
            panel_top = height - max(36 if show_symbol or control.light or control.glow else 0, text_area + 7) if (
                playlist_cover) else min(height - 64, height - text_area - 7)
            # A arte está fora da área de ícones, texto e feedback.
            cr.save()
            cr.rectangle(0, panel_top, width, height - panel_top)
            cr.clip()
            size, x, y = 28 if playlist_cover else 33, 8, panel_top + 4
            if playlist_cover:
                cr.save()
                cr.translate(0, panel_top)
                _status_overlay(cr, width, height - panel_top, control)
                cr.restore()
        if show_symbol:
            _draw_symbol(cr, symbol, style, state_layer, replacement, x, y, size, opacity)
        if control is not None and control.official_mark and replacement is not None:
            mark_size = min(25, size / 2)
            _draw_symbol(cr, control.official_mark, replace(style, symbol_rotation=0),
                         ImageLayer(), None, x + size - mark_size, y + size - mark_size, mark_size, opacity)

        for row, line in enumerate(lines):
            left = (44 if show_symbol else 10) if intact is not None else 10 + round(width * style.text_x / 100)
            top = max(panel_top + 3, height - text_area - 1) if intact is not None else (
                height - text_area - 1 + round(height * style.text_y / 100))
            draw_text(cr, line, left, top + row * (text_size + 3),
                      width - 10 - left if intact is not None else width - 20,
                      style.font, text_size, text_color, alignment=style.text_align)
        if intact is not None:
            cr.restore()
        if bar is not None:
            _volume_bar(cr, width, height - (29 if feedback.label else 10), bar)
        if group:
            cr.pop_group_to_source()
            cr.paint_with_alpha(control.opacity / 100)
        _feedback_ring(cr, width, height, style.radius, feedback)
        if feedback.label:
            draw_text(cr, feedback.label, 12, height - 23, width - 24, style.font, 13,
                      FEEDBACK_COLORS.get(feedback.tone, "#f0f2f5"), alignment="center")
        if intact is not None:
            _paint_art(cr, intact, ImageLayer(), pad, pad, width - 2 * pad, panel_top - pad - (0 if playlist_cover else 5))
        return png_bytes(image)
