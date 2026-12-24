"""Estado visual de Mídia na Wide Key, com layout derivado do MPRIS Now Playing (MIT)."""

from dataclasses import dataclass, replace
import re

from .appearance import Appearance, color, number, plain_text
from .services import ArtworkImage
from .mpris_state import Loop, MediaState, Playback, Track

KIND = "widekey"
WIDTH, HEIGHT = 452, 196
BACKGROUND = "#10151c"
ACCENT = "#67e8ba"
SELECTOR = re.compile(r"[A-Za-z0-9_-]+(?:\.[A-Za-z0-9_-]+)*")
INTERVALS = (250, 500, 1000, 2000, 5000)
MOTION_MS = 125
FONT = "Inter, Noto Sans, Sans"

# Esquerda e direita são posições explícitas quando a composição usa duas colunas.
LAYOUTS = ("classic", "reverse", "compact", "center", "metadata")
TEXT_DEFAULTS = {
    "Playback": (16, ""), "Title": (29, "#f3f7f6"), "Artist": (20, "#cbdbdb"),
    "Album": (16, "#a5b7b8"), "Custom": (16, "#cbd6d5"), "Volume": (14, "#cbd6d5"),
    "Shuffle": (14, "#cbd6d5"), "Repeat": (14, "#cbd6d5"), "Elapsed": (15, "#cbd6d5"),
    "Like": (14, "#cbd6d5"), "Remaining": (15, "#cbd6d5"), "Duration": (15, "#cbd6d5"),
}
ORDER_DEFAULTS = {
    "Playback": 10, "Title": 20, "Artist": 30, "Album": 40, "Custom": 50,
    "Indicators": 60, "Progress": 70, "Times": 80,
}


def choice(value, values, default):
    return value if value in values else default


@dataclass(frozen=True)
class WideOptions:
    mode: str = "auto"
    preferred: str = ""
    priority: tuple[str, ...] = ("spotify",)
    interval_ms: int = 1000
    animation_ms: int = 0

    @classmethod
    def read(cls, raw):
        preferred = raw.get("widePreferred")
        priority = raw.get("widePriority", "spotify")
        mode = raw.get("widePlayerMode")
        interval = raw.get("wideIntervalMs")
        return cls(mode if mode in ("auto", "preferred", "follow") else "auto",
                   preferred if valid_selectors(preferred, multiple=False) else "",
                   tuple(part.strip() for part in priority.split(",") if part.strip())
                   if valid_selectors(priority) else ("spotify",),
                   interval if type(interval) is int and interval in INTERVALS else 1000,
                   number(raw.get("wideAnimationMs"), 0, 2000, 0))

    def to_host(self):
        return {"widePlayerMode": self.mode, "widePreferred": self.preferred,
                "widePriority": ", ".join(self.priority), "wideIntervalMs": self.interval_ms,
                "wideAnimationMs": self.animation_ms}


def valid_selectors(value, *, multiple=True):
    if not isinstance(value, str) or len(value) > 512:
        return False
    if not value:
        return True
    parts = map(str.strip, value.split(",")) if multiple else (value,)
    return all(SELECTOR.fullmatch(part) for part in parts)


FLAGS = {
    "showCover": True, "cropCover": True, "showTitle": True, "showArtist": True,
    "showAlbum": False, "showPlayback": True, "showProgress": True,
    "showElapsed": True, "showDuration": True, "showRemaining": False,
    "showIdle": True, "showError": True, "dimCover": False,
    "showVolume": False, "showShuffle": False, "showRepeat": False, "showLike": False,
    "showUnknown": False, "autoAccent": False,
}
APPEARANCE_KEYS = (
    "schemaVersion", "backgroundMode", "backgroundColor", "gradientColor", "gradientAngle",
    "backgroundOpacity", "backgroundDarken", "background", "radius", "noMusic", "unavailable",
)


@dataclass(frozen=True)
class WideStyle:
    base: Appearance
    flags: frozenset[str]
    accent: str
    dim: int
    blur: int
    font: str
    text: str
    typography: tuple[tuple[int, str], ...]
    bar_width: int
    bar_color: str
    layout: str
    cover_position: str
    cover_size: int
    cover_radius: int
    margin: int
    gap: int
    align: str
    order: tuple[int, ...]
    overflow: str
    scroll_speed: int

    @classmethod
    def read(cls, raw):
        if raw is not None and not isinstance(raw, dict):
            return None
        supplied = raw or {}
        base = Appearance.read({"backgroundMode": "solid", "backgroundColor": BACKGROUND,
                                "radius": 0, **supplied} if raw is not None else
                               {"schemaVersion": 1, "backgroundMode": "solid",
                                "backgroundColor": BACKGROUND, "radius": 0}, playpause=True)
        if base is None:
            return None
        if supplied.get("backgroundMode", "solid") not in ("solid", "transparent", "gradient", "image", "cover", "blur"):
            base = replace(base, background_mode="solid")
        elif supplied.get("backgroundMode") == "blur":
            base = replace(base, background_mode="blur")
        flags = frozenset(key for key, default in FLAGS.items()
                          if (supplied[key] if type(supplied.get(key)) is bool else default))
        return cls(replace(base, play=None), flags, color(supplied.get("accent"), ACCENT),
                   number(supplied.get("wideDim"), 0, 100, 42),
                   number(supplied.get("wideBlur"), 0, 100, 55),
                   plain_text(supplied.get("font"), 60).strip() or FONT,
                   plain_text(supplied.get("wideText"), 80),
                   tuple((number(supplied.get(f"wide{key}Size"), 8, 40, size),
                          color(supplied.get(f"wide{key}Color"), shade))
                         for key, (size, shade) in TEXT_DEFAULTS.items()),
                   number(supplied.get("wideBarWidth"), 1, 20, 6),
                   color(supplied.get("wideBarColor"), ""),
                   choice(supplied.get("wideLayout"), LAYOUTS, "classic"),
                   choice(supplied.get("wideCoverPosition"), ("auto", "left", "right"), "auto"),
                   number(supplied.get("wideCoverSize"), 48, 168, 158),
                   number(supplied.get("wideCoverRadius"), 0, 84, 12),
                   number(supplied.get("wideMargin"), 6, 40, 16),
                   number(supplied.get("wideGap"), 0, 32, 16),
                   choice(supplied.get("wideAlign"), ("auto", "left", "center", "right"), "auto"),
                   tuple(number(supplied.get(f"wide{key}Order"), 0, 99, rank)
                         for key, rank in ORDER_DEFAULTS.items()),
                   choice(supplied.get("wideOverflow"), ("ellipsis", "clip", "scroll"), "ellipsis"),
                   number(supplied.get("wideScrollSpeed"), 8, 96, 32))

    def to_host(self):
        base = self.base.to_host()
        base["noMusic"] = self.base.no_music.to_host()
        return {**{key: base[key] for key in APPEARANCE_KEYS},
                **{key: key in self.flags for key in FLAGS}, "accent": self.accent, "wideDim": self.dim,
                "wideBlur": self.blur, "font": self.font, "wideText": self.text,
                "wideBarWidth": self.bar_width, "wideBarColor": self.bar_color,
                "wideLayout": self.layout, "wideCoverPosition": self.cover_position,
                "wideCoverSize": self.cover_size, "wideCoverRadius": self.cover_radius,
                "wideMargin": self.margin, "wideGap": self.gap, "wideAlign": self.align,
                "wideOverflow": self.overflow, "wideScrollSpeed": self.scroll_speed,
                **{f"wide{key}Order": rank for key, rank in zip(ORDER_DEFAULTS, self.order)},
                **{f"wide{key}{suffix}": value for key, look in zip(TEXT_DEFAULTS, self.typography)
                   for suffix, value in zip(("Size", "Color"), look)}}

    @property
    def thumbnail(self):
        return "showCover" in self.flags and self.layout != "compact"

    @property
    def wants_cover(self):
        return self.thumbnail or self.base.background_mode in ("cover", "blur") or "autoAccent" in self.flags

    @property
    def cover_stacked(self):
        return self.thumbnail and self.layout == "center" and self.cover_position == "auto"

    def geometry(self):
        margin = self.margin
        if self.cover_stacked:
            size = min(self.cover_size, 60, HEIGHT - 2 * margin - 92)
            return ((WIDTH - size) // 2, margin, size), (margin, WIDTH - 2 * margin)
        size = min(self.cover_size, HEIGHT - 2 * margin) if self.thumbnail else 0
        if self.layout == "metadata" and size:
            size = min(size, 92)
        right = self.cover_position == "right" or (self.cover_position == "auto" and self.layout == "reverse")
        cover_x = WIDTH - margin - size if right else margin
        cover_y = (HEIGHT - size) // 2
        reserved = size + self.gap if size else 0
        x = margin if right else margin + reserved
        return (cover_x, cover_y, size), (x, WIDTH - 2 * margin - reserved)

    @property
    def alignment(self):
        return ("center" if self.layout == "center" else "left") if self.align == "auto" else self.align


DEFAULT_STYLE = WideStyle.read(None)


@dataclass(frozen=True)
class WideFrame:
    state: Playback
    active: bool = False
    title: str = ""
    artist: str = ""
    album: str = ""
    progress: int | None = None
    elapsed: int | None = None
    duration: int | None = None
    remaining: int | None = None
    cover: ArtworkImage | None = None
    stopped_with_media: bool = False
    indicators: tuple[tuple[str, str], ...] = ()
    scroll: int = 0
    opacity: int = 8


LOOP_LABELS = {Loop.OFF: "Desl.", Loop.ALL: "Tudo", Loop.ONE: "Faixa"}


def indicators(state, flags, liked):
    values = (
        ("Volume", "Volume", f"{state.volume:.0%}" if state.volume is not None else None),
        ("Shuffle", "Aleat.", {True: "Lig.", False: "Desl."}.get(state.shuffle)),
        ("Repeat", "Repet.", LOOP_LABELS.get(state.loop)),
    )
    result = tuple((key, f"{label} {value if value is not None else '—'}")
                 for key, label, value in values
                 if f"show{key}" in flags and (value is not None or "showUnknown" in flags))

    if "showLike" in flags:
        label = {"on": "Curtida", "off": "Não curtida"}.get(liked)
        if label is not None or (liked is not None and "showUnknown" in flags):
            result += (("Like", label or "Curtida —"),)
    return result


def project(state: MediaState, style: WideStyle, now: float, cover: ArtworkImage | None = None, *, liked=None):
    active = state.playback in (Playback.PLAYING, Playback.PAUSED) and state.has_media
    if not active:
        return WideFrame(state.playback, stopped_with_media=state.playback is Playback.STOPPED and state.has_media)
    flags = style.flags
    duration, position = state.track.duration_us, state.position_at(now)
    _, (_, width) = style.geometry()
    progress = round(width * position / duration) if (
        duration and position is not None and "showProgress" in flags) else None
    return WideFrame(
        state.playback, True,
        (plain_text(state.track.title, 512).strip() or "Sem título") if "showTitle" in flags else "",
        plain_text(state.track.artist, 512) if "showArtist" in flags else "",
        plain_text(state.track.album, 512) if "showAlbum" in flags else "",
        progress, position // 1_000_000 if position is not None and "showElapsed" in flags else None,
        duration // 1_000_000 if duration is not None and "showDuration" in flags else None,
        (duration - position) // 1_000_000 if (
            duration and position is not None and "showRemaining" in flags) else None,
        cover if style.wants_cover else None,
        indicators=indicators(state, flags, liked),
    )


def advances(state: MediaState, style: WideStyle, now: float) -> bool:
    position, duration = state.position_at(now), state.track.duration_us
    return (state.playback is Playback.PLAYING and state.rate is not None and position is not None
            and (position > 0 if state.rate < 0 else duration is None or position < duration)
            and ("showElapsed" in style.flags
                 or bool(duration and style.flags.intersection(("showProgress", "showRemaining")))))


def example(name: str) -> MediaState:
    if name == "unavailable":
        return MediaState()
    if name == "empty":
        return MediaState(playback=Playback.STOPPED)
    return MediaState(playback=Playback.PAUSED if name == "paused" else Playback.PLAYING,
                      track=Track(title="Maré de estrelas", artist="Luz do Norte", album="Horizonte",
                                  duration_us=228_000_000), position_base_us=91_000_000,
                      volume=.62, shuffle=True, loop=Loop.ALL)


@dataclass
class WideMotion:
    """Usa tempo monotônico e guarda somente a identidade e o início da faixa atual."""

    identity: tuple | None = None
    style: WideStyle | None = None
    duration: int = 0
    started: float = 0
    transition: bool = False
    moving: bool = False
    position_time: float | None = None

    def update(self, state, style, animation_ms, now):
        identity = (state.player, state.track.identity) if (
            state.has_media and state.playback in (Playback.PLAYING, Playback.PAUSED)
        ) else None
        settings_changed = self.style != style or self.duration != animation_ms
        if identity != self.identity or settings_changed:
            self.transition = bool(not settings_changed and self.identity and identity
                                   and self.identity[0] == identity[0] and animation_ms)
            self.identity, self.style, self.duration, self.started = identity, style, animation_ms, now
            self.position_time = now

    def apply(self, frame, distance, now):
        elapsed = max(0, now - self.started)
        step = MOTION_MS / 1000
        phase_time = int((elapsed + .005) / step) * step
        if self.transition and elapsed * 1000 >= self.duration:
            self.transition = False
        opacity = min(8, round(8 * phase_time * 1000 / self.duration)) if self.transition else 8
        scroll = 0
        if distance:
            travel = distance / self.style.scroll_speed
            phase = phase_time % (2 * travel + 2)
            scroll = round(self.style.scroll_speed * max(0, min(phase - 1, travel, 2 * travel + 2 - phase)))
        self.moving = bool(distance or self.transition)
        return replace(frame, scroll=scroll, opacity=opacity), self.moving
