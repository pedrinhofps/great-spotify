"""Configuração visual versionada e independente da ação de mídia."""

from __future__ import annotations

import re
from dataclasses import dataclass

VERSION = 1
ASSET_ID = re.compile(r"[a-f0-9]{64}")
COLOR = re.compile(r"#[0-9a-fA-F]{6}")
RGB = re.compile(r"(?:rgb\(\s*([0-9]{1,3})\s*,\s*([0-9]{1,3})\s*,\s*([0-9]{1,3})\s*\)|([0-9]{1,3})\s*,\s*([0-9]{1,3})\s*,\s*([0-9]{1,3}))", re.I)
ALIGN = ("left", "center", "right")
ACTION_SYMBOLS = {
    "next": "next", "previous": "previous", "playpause": "play", "volumeup": "volumeup",
    "volumedown": "volumedown", "mute": "mute", "shuffle": "shuffle", "repeat": "repeat", "like": "like", "playlist": "playlist",
}
BACKGROUNDS = ("solid", "transparent", "gradient")


def number(value: object, minimum: int, maximum: int, default: int) -> int:
    if type(value) in (int, float) and minimum <= value <= maximum and value == int(value):
        return int(value)
    return default


def color(value: object, default: str) -> str:
    if not isinstance(value, str) or len(value) > 32:
        return default
    value = value.strip()
    if COLOR.fullmatch(value):
        return value.lower()
    match = RGB.fullmatch(value)
    if match:
        channels = [int(channel) for channel in match.groups() if channel is not None]
        if max(channels) <= 255:
            return "#" + "".join(f"{channel:02x}" for channel in channels)
    return default


def plain_text(value: object, limit: int, default: str = "") -> str:
    if not isinstance(value, str):
        return default
    return "".join(c for c in value[:limit] if c >= " " and not 0xD800 <= ord(c) <= 0xDFFF)


@dataclass(frozen=True)
class ImageLayer:
    asset: str = ""
    scale: int = 100
    x: int = 0
    y: int = 0
    crop: bool = False
    opacity: int = 100

    @classmethod
    def read(cls, raw: object, *, crop: bool = False) -> ImageLayer:
        if not isinstance(raw, dict):
            return cls(crop=crop)
        asset = raw.get("asset")
        return cls(
            asset=asset if isinstance(asset, str) and ASSET_ID.fullmatch(asset) else "",
            scale=number(raw.get("scale"), 10, 400, 100),
            x=number(raw.get("x"), -100, 100, 0),
            y=number(raw.get("y"), -100, 100, 0),
            crop=raw["crop"] if type(raw.get("crop")) is bool else crop,
            opacity=number(raw.get("opacity"), 0, 100, 100),
        )

    def to_host(self) -> dict:
        return {"asset": self.asset, "scale": self.scale, "x": self.x, "y": self.y,
                "crop": self.crop, "opacity": self.opacity}


@dataclass(frozen=True)
class PlayOptions:
    cover_crop: bool = True
    dim_paused: bool = True
    pause_darken: int = 42
    show_icon: bool = True
    show_title: bool = True
    show_artist: bool = False
    show_progress: bool = False
    separate_background: bool = False

    @classmethod
    def read(cls, raw: dict) -> PlayOptions:
        def boolean(name: str, default: bool) -> bool:
            return raw[name] if type(raw.get(name)) is bool else default

        return cls(
            boolean("coverCrop", True), boolean("dimPaused", True),
            number(raw.get("pauseDarken"), 0, 100, 42), boolean("showIcon", True),
            boolean("showTitle", True), boolean("showArtist", False),
            boolean("showProgress", False), boolean("backgroundUsesMode", False),
        )

    def to_host(self) -> dict:
        return {
            "coverCrop": self.cover_crop, "dimPaused": self.dim_paused, "pauseDarken": self.pause_darken,
            "showIcon": self.show_icon, "showTitle": self.show_title, "showArtist": self.show_artist,
            "showProgress": self.show_progress, "backgroundUsesMode": self.separate_background,
        }


@dataclass(frozen=True)
class Appearance:
    background_mode: str = "solid"
    background_color: str = "#141820"
    gradient_color: str = "#354254"
    gradient_angle: int = 90
    radius: int = 24
    symbol_color: str = "#f0f2f5"
    symbol_size: int = 84
    text: str = ""
    font: str = "Sans"
    text_color: str = "#f0f2f5"
    text_size: int = 19
    background: ImageLayer = ImageLayer(crop=True)
    symbol: ImageLayer = ImageLayer()
    unavailable: ImageLayer = ImageLayer()
    unsupported: ImageLayer = ImageLayer()
    background_opacity: int = 100
    background_darken: int = 0
    symbol_align: str = "center"
    symbol_x: int = 0
    symbol_y: int = 0
    symbol_opacity: int = 100
    symbol_rotation: int = 0
    text_visible: bool = True
    text_align: str = "center"
    text_x: int = 0
    text_y: int = 0
    play: PlayOptions | None = None
    no_music: ImageLayer = ImageLayer(crop=True)

    @classmethod
    def read(cls, raw: object, *, playpause: bool = False, like: bool = False, playlist: bool = False) -> Appearance | None:
        """Ausência representa o padrão legado. Versão desconhecida não é reinterpretada."""
        default = cls(background_mode="cover" if playpause or playlist else "solid",
                      radius=0 if playpause else cls.radius, play=PlayOptions() if playpause else None)
        if raw is None:
            return default
        if (not isinstance(raw, dict) or type(raw.get("schemaVersion")) not in (int, float)
                or raw["schemaVersion"] != VERSION):
            return None
        mode = raw.get("backgroundMode")
        modes = (*BACKGROUNDS, "cover", "image") if playpause or like or playlist else BACKGROUNDS
        background = ImageLayer.read(raw.get("background"), crop=True)
        if mode is None and playpause and background.asset and not raw.get("backgroundUsesMode"):
            mode = "solid"  # A 3B permitia uma camada de imagem sobre o fundo sólido implícito.
        return cls(
            background_mode=mode if mode in modes else default.background_mode,
            background_color=color(raw.get("backgroundColor"), default.background_color),
            gradient_color=color(raw.get("gradientColor"), default.gradient_color),
            gradient_angle=number(raw.get("gradientAngle"), 0, 359, default.gradient_angle),
            radius=number(raw.get("radius"), 0, 98, cls.radius if playpause and mode in (*BACKGROUNDS, "image") else default.radius),
            symbol_color=color(raw.get("symbolColor"), default.symbol_color),
            symbol_size=number(raw.get("symbolSize"), 16, 172, default.symbol_size),
            text=plain_text(raw.get("text"), 80),
            font=plain_text(raw.get("font"), 60, default.font).strip() or default.font,
            text_color=color(raw.get("textColor"), default.text_color),
            text_size=number(raw.get("textSize"), 8, 40, default.text_size),
            background=background,
            symbol=ImageLayer.read(raw.get("symbol")),
            unavailable=ImageLayer.read(raw.get("unavailable")),
            unsupported=ImageLayer.read(raw.get("unsupported")),
            background_opacity=number(raw.get("backgroundOpacity"), 0, 100, 100),
            background_darken=number(raw.get("backgroundDarken"), 0, 100, 0),
            symbol_align=raw["symbolAlign"] if raw.get("symbolAlign") in ALIGN else default.symbol_align,
            symbol_x=number(raw.get("symbolX"), -100, 100, 0),
            symbol_y=number(raw.get("symbolY"), -100, 100, 0),
            symbol_opacity=number(raw.get("symbolOpacity"), 0, 100, 100),
            symbol_rotation=number(raw.get("symbolRotation"), -180, 180, 0),
            text_visible=raw["textVisible"] if type(raw.get("textVisible")) is bool else True,
            text_align=raw["textAlign"] if raw.get("textAlign") in ALIGN else default.text_align,
            text_x=number(raw.get("textX"), -100, 100, 0),
            text_y=number(raw.get("textY"), -100, 100, 0),
            play=PlayOptions.read(raw) if playpause else None,
            no_music=ImageLayer.read(raw.get("noMusic"), crop=True) if playpause or like or playlist else default.no_music,
        )

    def to_host(self) -> dict:
        settings = {
            "schemaVersion": VERSION, "backgroundMode": self.background_mode,
            "backgroundColor": self.background_color, "gradientColor": self.gradient_color,
            "gradientAngle": self.gradient_angle, "radius": self.radius,
            "symbolColor": self.symbol_color, "symbolSize": self.symbol_size, "text": self.text,
            "font": self.font, "textColor": self.text_color, "textSize": self.text_size,
            "background": self.background.to_host(), "symbol": self.symbol.to_host(),
            "unavailable": self.unavailable.to_host(), "unsupported": self.unsupported.to_host(),
            "backgroundOpacity": self.background_opacity, "backgroundDarken": self.background_darken,
            "symbolAlign": self.symbol_align, "symbolX": self.symbol_x, "symbolY": self.symbol_y,
            "symbolOpacity": self.symbol_opacity, "symbolRotation": self.symbol_rotation,
            "textVisible": self.text_visible, "textAlign": self.text_align,
            "textX": self.text_x, "textY": self.text_y,
        }
        if self.no_music.asset:
            settings["noMusic"] = self.no_music.to_host()
        if self.play is not None:
            settings.update(self.play.to_host(), noMusic=self.no_music.to_host())
        return settings
