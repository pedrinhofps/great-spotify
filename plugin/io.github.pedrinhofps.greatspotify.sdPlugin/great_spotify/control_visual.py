"""Opções e projeção visual dos controles locais a partir do snapshot MPRIS."""

from dataclasses import dataclass, replace
import math

from .appearance import ImageLayer, color, number, plain_text
from .mpris_state import Loop, MediaState

VOLUME_KEYS = ("volumeup", "volumedown")
STATE_KEYS = ("mute", "shuffle", "repeat", "like", "playlist")
LIGHT_KEYS = ("shuffle", "repeat", "playlist")
VARIANTS = ("off", "on", "one")
IMAGE_KEYS = {"off": "stateOff", "on": "stateOn", "one": "stateOne"}
LABELS = {
    "like": ("Não curtida", "Curtida", ""),
    "playlist": ("Inativa", "Em reprodução", "Em pausa"),
    "mute": ("Silenciado", "Som ativo", ""),
    "shuffle": ("Inativo", "Ativo", ""),
    "repeat": ("Desativada", "Repetir tudo", "Uma faixa"),
}
SYMBOL_VARIANTS = {
    "mute": ("mute", "sound", "mute"),
    "shuffle": ("shuffle-off", "shuffle", "shuffle-off"),
    "repeat": ("repeat-off", "repeat", "repeat-one"),
}
LOOP_INDEX = {Loop.OFF: 0, Loop.ALL: 1, Loop.ONE: 2}
MINT = "#9adbd4"


@dataclass(frozen=True)
class StateLook:
    text: str
    color: str
    opacity: int
    image: ImageLayer
    text_color: str = ""
    text_size: int = 0

    @classmethod
    def read(cls, raw: object, layer: object, default_text: str, *, translucent: bool, text_style=False):
        raw = raw if isinstance(raw, dict) else {}
        return cls(plain_text(raw.get("text"), 60, default_text), color(raw.get("color"), ""),
                   number(raw.get("opacity"), 0, 100, 100) if translucent else 100, ImageLayer.read(layer),
                   color(raw.get("textColor"), "") if text_style else "",
                   number(raw.get("textSize"), 8, 40, 0) if text_style else 0)

    def to_host(self) -> dict:
        return {"text": self.text, "color": self.color, "opacity": self.opacity}


@dataclass(frozen=True)
class ControlVisual:
    animate: bool = True
    animation_ms: int = 240
    intensity: int = 65
    feedback_ms: int = 520
    volume_mode: str = "off"
    volume_ms: int = 1000
    show_step: bool = False
    show_bar: bool = False
    bar_color: str = MINT
    bar_width: int = 6
    state_text: bool = False
    indicator: bool = False
    indicator_color: str = MINT
    indicator_size: int = 10
    indicator_x: int = 84
    indicator_y: int = 16
    glow: bool = False
    looks: tuple[StateLook, ...] = ()
    like_symbol: str = "circle"
    show_title: bool = False
    show_artist: bool = False
    cover_crop: bool = True
    cover_darken: int = 0
    like_animation: bool = True
    like_animation_ms: int = 550
    like_intensity: int = 70
    show_error: bool = True
    show_symbol: bool | None = None

    @classmethod
    def read(cls, visual: object, kind: str):
        style = visual if isinstance(visual, dict) else {}
        raw = style.get("controls")
        raw = raw if isinstance(raw, dict) else {}

        def numeric(key, low, high, default):
            return number(raw.get(key), low, high, default)

        mode = raw.get("volumeMode")
        modes = ("off",)
        if kind in (*VOLUME_KEYS, "mute"):
            modes += ("always",)
        if kind in VOLUME_KEYS:
            modes += ("pressed",)
        like_style = raw.get("likeSymbol")
        return cls(
            animate=raw.get("animate") is not False,
            animation_ms=numeric("animationMs", 100, 1000, 240),
            intensity=numeric("animationIntensity", 10, 100, 65),
            feedback_ms=numeric("feedbackMs", 0, 3000, 520) if kind != "mute" else 520,
            volume_mode=mode if mode in modes else "off",
            volume_ms=numeric("volumeMs", 250, 5000, 1000),
            show_step=kind in VOLUME_KEYS and raw.get("showStep") is True,
            show_bar=kind in (*VOLUME_KEYS, "mute") and raw.get("showBar") is True,
            bar_color=color(raw.get("barColor"), MINT),
            bar_width=numeric("barWidth", 2, 16, 6),
            state_text=kind in STATE_KEYS and raw.get("showStateText") is True,
            indicator=raw.get("indicator") is True if kind == "playlist" else kind in LIGHT_KEYS and raw.get("indicator") is not False,
            indicator_color=color(raw.get("indicatorColor"), MINT),
            indicator_size=numeric("indicatorSize", 4, 32, 10),
            indicator_x=numeric("indicatorX", 0, 100, 84),
            indicator_y=numeric("indicatorY", 0, 100, 16),
            glow=kind in (*LIGHT_KEYS, "like") and raw.get("glow") is True,
            looks=tuple(StateLook.read(raw.get(name), style.get(IMAGE_KEYS[name]), label, translucent=kind in (*LIGHT_KEYS, "like"),
                                       text_style=kind in ("like", "playlist"))
                        for name, label in zip(VARIANTS, LABELS.get(kind, ())) if label),
            like_symbol=like_style if like_style in ("circle", "plain", "heart") else "circle",
            show_title=raw.get("playlistName" if kind == "playlist" else "likeTitle") is True,
            show_artist=raw.get("playlistCount" if kind == "playlist" else "likeArtist") is True,
            cover_crop=raw.get("playlistCoverCrop" if kind == "playlist" else "likeCoverCrop") is not False,
            cover_darken=numeric("playlistCoverDarken" if kind == "playlist" else "likeCoverDarken", 0, 100, 0),
            like_animation=raw.get("likeAnimation") is not False,
            like_animation_ms=numeric("likeAnimationMs", 100, 1500, 550),
            like_intensity=numeric("likeIntensity", 10, 100, 70),
            show_error=raw.get("playlistError") is True if kind == "playlist" else raw.get("likeError") is not False,
            show_symbol=raw.get("playlistShowSymbol") if type(raw.get("playlistShowSymbol")) is bool else None,
        )

    def host_fields(self, kind: str) -> dict:
        settings = {"animate": self.animate, "animationMs": self.animation_ms,
                    "animationIntensity": self.intensity}
        if kind != "mute":
            settings["feedbackMs"] = self.feedback_ms
        if kind in (*VOLUME_KEYS, "mute"):
            settings.update(volumeMode=self.volume_mode, showBar=self.show_bar,
                            barColor=self.bar_color, barWidth=self.bar_width)
        if kind in VOLUME_KEYS:
            settings.update(showStep=self.show_step, volumeMs=self.volume_ms)
        if kind in STATE_KEYS:
            settings.update(showStateText=self.state_text)
            settings.update((key, look.to_host()) for key, look in zip(VARIANTS, self.looks))
        if kind in LIGHT_KEYS:
            settings.update(indicator=self.indicator, indicatorColor=self.indicator_color, indicatorSize=self.indicator_size,
                            indicatorX=self.indicator_x, indicatorY=self.indicator_y, glow=self.glow)
        if kind == "like":
            settings.update(glow=self.glow, likeSymbol=self.like_symbol, likeTitle=self.show_title,
                            likeArtist=self.show_artist, likeCoverCrop=self.cover_crop, likeCoverDarken=self.cover_darken,
                            likeAnimation=self.like_animation, likeAnimationMs=self.like_animation_ms,
                            likeIntensity=self.like_intensity, likeError=self.show_error)
        if kind == "playlist":
            settings.update(playlistName=self.show_title, playlistCount=self.show_artist,
                            playlistCoverCrop=self.cover_crop, playlistCoverDarken=self.cover_darken,
                            playlistError=self.show_error)
            if self.show_symbol is not None:
                settings["playlistShowSymbol"] = self.show_symbol
        if kind in ("like", "playlist"):
            for key, look in zip(VARIANTS, self.looks):
                settings[key].update(textColor=look.text_color, textSize=look.text_size)
        return {"controls": settings, **{IMAGE_KEYS[key]: look.image.to_host() for key, look in zip(VARIANTS, self.looks)}}


@dataclass(frozen=True)
class Feedback:
    label: str = ""
    tone: str = ""
    pulse: int = 0
    temporary_volume: bool = False
    burst: int = 0


@dataclass(frozen=True)
class ControlFrame:
    symbol: str = ""
    color: str = ""
    image: ImageLayer = ImageLayer()
    opacity: int = 100
    lines: tuple[str, ...] = ()
    bar: tuple[int, str, int] | None = None  # Largura relativa, cor e espessura.
    light: tuple[bool, str, int, int, int] | None = None
    glow: str = ""
    feedback: Feedback = Feedback()
    like: bool = False
    cover_crop: bool = True
    cover_darken: int = 0
    text_color: str = ""
    text_size: int = 0
    official_mark: str = ""
    state_label: str = ""
    playlist: bool = False
    show_symbol: bool = True


def state_index(kind: str, state: MediaState) -> int | None:
    if kind == "mute" and state.volume is not None:
        return int(state.volume > 0 and not state.muted)
    if kind == "shuffle" and state.shuffle is not None:
        return int(state.shuffle)
    return LOOP_INDEX.get(state.loop) if kind == "repeat" else None


def control_frame(kind: str, state: MediaState, style: ControlVisual, step: int | None = None,
                  feedback: Feedback = Feedback()) -> ControlFrame | None:
    frame = ControlFrame(feedback=replace(feedback, temporary_volume=False))
    lines = []
    index = state_index(kind, state)
    if index is not None:
        active = index > 0
        look = style.looks[index]
        light = (active, style.indicator_color, style.indicator_size, style.indicator_x, style.indicator_y)
        frame = replace(frame, symbol=SYMBOL_VARIANTS[kind][index], color=look.color,
                        image=look.image, opacity=look.opacity, light=light if style.indicator else None,
                        glow=style.indicator_color if active and style.glow else "")
        if style.state_text and look.text:
            lines.append(look.text)
    volume = state.volume
    if volume is not None and math.isfinite(volume):
        if style.volume_mode == "always" or style.volume_mode == "pressed" and feedback.temporary_volume:
            # A leitura pode superar 100% em alguns mixers. Só a barra é limitada a 100%.
            lines.append(f"{volume:.0%}" if volume < 10_000 else ">999999%")
        if style.show_bar:
            frame = replace(frame, bar=(round(min(1., max(0., volume)) * 172), style.bar_color, style.bar_width))
    if step is not None and style.show_step:
        lines.append(f"Passo {step} p.p.")
    frame = replace(frame, lines=tuple(lines))
    return frame if frame != ControlFrame() else None


def sample_control(kind: str, choice: str, style: ControlVisual, step: int | None) -> ControlFrame | None:
    """Estados de exemplo explícitos, sem leitura ou escrita no player."""
    volumes = {"low": .24, "high": .78, "off": 0.0}
    sample = MediaState(volume=volumes.get(choice, .57), shuffle=choice != "off",
                        loop={"off": Loop.OFF, "one": Loop.ONE}.get(choice, Loop.ALL))
    feedback = {
        "pressed": Feedback(pulse=round(style.intensity * .8) if style.animate else 0, temporary_volume=True),
        "temporary-volume": Feedback(temporary_volume=True),
        "error": Feedback("Falha no comando", "error", temporary_volume=True),
    }.get(choice, Feedback())
    return control_frame(kind, sample, style, step, feedback)
