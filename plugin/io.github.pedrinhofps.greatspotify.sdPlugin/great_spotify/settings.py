"""Configurações de uma instância, persistidas pelo host."""

from dataclasses import dataclass
from enum import Enum

from .appearance import ACTION_SYMBOLS, Appearance, number
from .control_visual import ControlVisual, IMAGE_KEYS
from .mpris_state import LOOPS, Loop
from .playlist_options import PlaylistOptions
from .wide import KIND as WIDE_KIND, WideOptions, WideStyle

ACTION_PREFIX = "io.github.pedrinhofps.greatspotify."
SCHEMA_VERSION = 2
BASE_VERSION = 1
MAX_REVISION = 2**53 - 1


class PreviousMode(str, Enum):
    PREVIOUS = "previous"
    RESTART = "restart"
    THRESHOLD = "threshold"


class RestoreMode(str, Enum):
    MEMORY = "memory"
    FIXED = "fixed"


class RepeatMode(str, Enum):
    CYCLE = "cycle"
    ALL = "all"
    ONE = "one"


DEFAULT_REPEAT_ORDER = (Loop.OFF, Loop.ALL, Loop.ONE)


@dataclass(frozen=True)
class PreviousOptions:
    mode: PreviousMode = PreviousMode.PREVIOUS
    threshold_seconds: int = 3

    def to_host(self) -> dict:
        return {"previousMode": self.mode.value, "restartThresholdSeconds": self.threshold_seconds}


@dataclass(frozen=True)
class VolumeOptions:
    step: int = 10
    limit: int = 100
    method: str = ""

    def to_host(self) -> dict:
        return {"volumeStep": self.step, "volumeLimit": self.limit, **_method_fields(self.method)}


@dataclass(frozen=True)
class MuteOptions:
    mode: RestoreMode = RestoreMode.MEMORY
    fixed_volume: int = 50
    method: str = ""

    def to_host(self) -> dict:
        return {"restoreMode": self.mode.value, "restoreVolume": self.fixed_volume, **_method_fields(self.method)}


@dataclass(frozen=True)
class RepeatOptions:
    mode: RepeatMode = RepeatMode.CYCLE
    order: tuple[Loop, ...] = DEFAULT_REPEAT_ORDER

    def to_host(self) -> dict:
        return {"repeatMode": self.mode.value, "repeatOrder": [item.value for item in self.order]}

    def next_loop(self, current: Loop) -> Loop:
        if self.mode is RepeatMode.ALL:
            return Loop.ALL
        if self.mode is RepeatMode.ONE:
            return Loop.ONE
        if current not in self.order:
            return self.order[0]
        return self.order[(self.order.index(current) + 1) % len(self.order)]


Options = PreviousOptions | VolumeOptions | MuteOptions | RepeatOptions | WideOptions | PlaylistOptions


@dataclass(frozen=True)
class Settings:
    debug_logging: bool = False
    revision: int = 0
    options: Options | None = None
    appearance: Appearance | None = None
    visual_compatible: bool = True
    control_visual: ControlVisual | None = None
    control_kind: str = ""
    follow_theme: bool = False
    theme_overrides: tuple[str, ...] = ()
    wide_style: WideStyle | None = None

    def to_host(self) -> dict:
        base = {
            "schemaVersion": SCHEMA_VERSION if self.options is not None else BASE_VERSION,
            "debugLogging": self.debug_logging,
            "revision": self.revision,
        }
        if self.options is not None:
            base.update(self.options.to_host())
        if self.appearance is not None:
            base["visual"] = self.appearance.to_host()
            if self.control_visual is not None and self.control_kind:
                base["visual"].update(self.control_visual.host_fields(self.control_kind))
        if self.wide_style is not None:
            base["visual"] = self.wide_style.to_host()
        if self.follow_theme or self.theme_overrides:
            base["themeLink"] = {"follow": self.follow_theme, "overrides": list(self.theme_overrides)}
        return base


def _mode(value: object, default: PreviousMode | RestoreMode | RepeatMode):
    try:
        return type(default)(value)
    except ValueError:
        return default


def _repeat_order(value: object) -> tuple[Loop, ...]:
    if (isinstance(value, list) and 2 <= len(value) <= len(LOOPS)
            and all(type(item) is str and item in LOOPS for item in value)
            and len(set(value)) == len(value)):
        return tuple(loop for loop in DEFAULT_REPEAT_ORDER if loop.value in value)
    return DEFAULT_REPEAT_ORDER


def _method_fields(method):
    return {"volumeMethod": method} if method else {}


def volume_method(settings):
    return (getattr(settings.options, "method", "") or "internal") if settings else "internal"


def _action_options(action: str, raw: dict) -> Options | None:
    method = raw.get("volumeMethod")
    if method not in ("internal", "mixer"):
        method = ""
    if action == ACTION_PREFIX + "playlist":
        return PlaylistOptions.read(raw)
    if action == ACTION_PREFIX + WIDE_KIND:
        return WideOptions.read(raw)
    if action == ACTION_PREFIX + "previous":
        return PreviousOptions(
            _mode(raw.get("previousMode"), PreviousMode.PREVIOUS),
            number(raw.get("restartThresholdSeconds"), 0, 3600, 3),
        )
    if action in (ACTION_PREFIX + "volumeup", ACTION_PREFIX + "volumedown"):
        default_limit = 100 if action.endswith(".volumeup") else 0
        return VolumeOptions(
            number(raw.get("volumeStep"), 1, 100, 10),
            number(raw.get("volumeLimit"), 0, 100, default_limit), method,
        )
    if action == ACTION_PREFIX + "mute":
        return MuteOptions(
            _mode(raw.get("restoreMode"), RestoreMode.MEMORY),
            number(raw.get("restoreVolume"), 1, 100, 50), method,
        )
    if action == ACTION_PREFIX + "repeat":
        return RepeatOptions(
            _mode(raw.get("repeatMode"), RepeatMode.CYCLE),
            _repeat_order(raw.get("repeatOrder")),
        )
    return None


def read_settings(raw: dict, action: str = "") -> Settings | None:
    """Migrar settings por contexto e preservar versões que a ação não reconhece."""
    version = raw.get("schemaVersion", 0)
    if type(version) not in (int, float) or version not in (0, BASE_VERSION, SCHEMA_VERSION):
        return None
    options = _action_options(action, raw if version == SCHEMA_VERSION else {})
    if version == SCHEMA_VERSION and options is None:
        return None
    field = "debug" if version == 0 else "debugLogging"
    revision = number(raw.get("revision"), 0, MAX_REVISION, 0) if version != 0 else 0
    appearance = None
    visual_compatible = True
    kind = action.removeprefix(ACTION_PREFIX)
    controls = None
    if kind in ACTION_SYMBOLS and raw.get("visual") is not None:
        appearance = Appearance.read(raw["visual"], playpause=kind == "playpause", like=kind == "like",
                                     playlist=kind == "playlist")
        visual_compatible = appearance is not None
        if visual_compatible and kind != "playpause" and any(
                key in raw["visual"] for key in ("controls", *IMAGE_KEYS.values())):
            controls = ControlVisual.read(raw["visual"], kind)
    wide_style = WideStyle.read(raw.get("visual")) if kind == WIDE_KIND else None
    if kind == WIDE_KIND:
        visual_compatible = wide_style is not None
    link = raw.get("themeLink")
    link = link if isinstance(link, dict) else {}
    overrides = link.get("overrides")
    overrides = tuple(item for item in overrides[:64] if type(item) is str and len(item) <= 64) if isinstance(overrides, list) else ()
    return Settings(debug_logging=raw.get(field) is True, revision=revision, options=options,
                    appearance=appearance, visual_compatible=visual_compatible,
                    control_visual=controls, control_kind=kind if controls is not None else "",
                    follow_theme=link.get("follow") is True, theme_overrides=overrides, wide_style=wide_style)
