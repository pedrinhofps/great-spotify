"""Campos compatíveis, precedência visual e documentos portáveis."""

from copy import deepcopy
from dataclasses import replace
import json

from .appearance import ACTION_SYMBOLS, Appearance
from .control_visual import ControlVisual, IMAGE_KEYS
from .protocol import reject_constant
from .settings import ACTION_PREFIX, read_settings
from .wide import KIND as WIDE_KIND, WideStyle

FORMAT = "great-spotify"
VERSION = 1
# O texto JSON viaja como string dentro da mensagem do inspector.
MAX_DOCUMENT = 640 * 1024
MODES = ("visual", "behavior", "all")
PERSONAL_ACTIONS = (*ACTION_SYMBOLS, WIDE_KIND)
LAYERS = {"background", "symbol", "unavailable", "unsupported", "noMusic", *IMAGE_KEYS.values()}
SEMANTIC = {"symbol", "unavailable", "unsupported", "noMusic", "text", *IMAGE_KEYS.values()}
GROUPS = {
    "backgroundMode": "Modo do fundo", "backgroundColor": "Cor do fundo",
    "gradientColor": "Cor final do gradiente", "gradientAngle": "Ângulo do gradiente",
    "backgroundOpacity": "Opacidade do fundo", "backgroundDarken": "Escurecimento",
    "background": "Imagem de fundo e enquadramento", "radius": "Raio das bordas",
    "accent": "Destaque manual", "wideBarColor": "Cor da barra de progresso da Wide Key",
    "symbolColor": "Cor do símbolo", "symbolSize": "Tamanho do símbolo",
    "symbolAlign": "Alinhamento do símbolo", "symbolX": "Posição horizontal do símbolo",
    "symbolY": "Posição vertical do símbolo", "symbolRotation": "Rotação do símbolo",
    "symbolOpacity": "Opacidade do símbolo", "font": "Fonte", "textColor": "Cor do texto",
    "textSize": "Tamanho do texto", "textVisible": "Visibilidade do texto",
    "textAlign": "Alinhamento do texto", "textX": "Posição horizontal do texto",
    "textY": "Posição vertical do texto", "controls.animate": "Pulso ao pressionar",
    "controls.animationMs": "Duração do pulso", "controls.animationIntensity": "Intensidade do pulso",
    "controls.feedbackMs": "Duração da confirmação visual", "controls.showBar": "Visibilidade da barra",
    "controls.barColor": "Cor da barra", "controls.barWidth": "Espessura da barra",
    "controls.indicator": "Indicador luminoso", "controls.indicatorColor": "Cor do indicador",
    "controls.indicatorSize": "Tamanho do indicador", "controls.indicatorX": "Posição horizontal do indicador",
    "controls.indicatorY": "Posição vertical do indicador", "controls.glow": "Brilho do indicador",
    "controls.showStateText": "Visibilidade do texto de estado",
    **{f"controls.{key}.{field}": f"{label} · {title}"
       for key, label in (("off", "Inativo"), ("on", "Ativo"), ("one", "Uma faixa"))
       for field, title in (("color", "cor"), ("opacity", "opacidade"))},
}
EXTENSION_ERROR = "A configuração contém campos ou valores incompatíveis."


class PersonalizationError(ValueError):
    pass


def require(condition, message=EXTENSION_ERROR):
    if not condition:
        raise PersonalizationError(message)


def strict_json(text):
    def unique(pairs):
        result = dict(pairs)
        require(len(result) == len(pairs), "O JSON contém campos duplicados.")
        return result

    return json.loads(text, parse_constant=reject_constant, object_pairs_hook=unique)


def name(value):
    require(isinstance(value, str) and 1 <= len(value.strip()) <= 64
            and all(char.isprintable() for char in value), "Informe um nome de 1 a 64 caracteres.")
    return value.strip()


def merge(base, patch):
    """Sobrepõe somente as folhas recebidas, preservando extensões locais."""
    result = deepcopy(base)
    for key, value in patch.items():
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = merge(result[key], value)
        else:
            result[key] = deepcopy(value)
    return result


def canonical_visual(kind, raw=None):
    appearance = WideStyle.read(raw) if kind == WIDE_KIND else Appearance.read(
        raw, playpause=kind == "playpause", like=kind == "like", playlist=kind == "playlist")
    require(appearance is not None, "Versão da aparência incompatível.")
    result = appearance.to_host()
    if kind == "like":
        result["noMusic"] = appearance.no_music.to_host()
    if kind not in ("playpause", WIDE_KIND):
        result.update(ControlVisual.read(raw, kind).host_fields(kind))
    return result


DEFAULT_VISUAL = {kind: canonical_visual(kind) for kind in PERSONAL_ACTIONS}
BEHAVIOR = {}
for kind in PERSONAL_ACTIONS:
    options = read_settings({}, ACTION_PREFIX + kind).options
    BEHAVIOR[kind] = options.to_host() if options else {}


def validate_fields(raw, schema, extensions=False):
    require(isinstance(raw, dict))
    for key, value in raw.items():
        if key not in schema:
            require(extensions)
        elif isinstance(schema[key], dict):
            validate_fields(value, schema[key], extensions)
        else:
            require(type(value) is type(schema[key]) and value == schema[key])


def field(raw, path):
    for key in path.split("."):
        if not isinstance(raw, dict) or key not in raw:
            return False, None
        raw = raw[key]
    return True, raw


def put(result, path, value):
    keys = path.split(".")
    for key in keys[:-1]:
        result = result.setdefault(key, {})
    result[keys[-1]] = deepcopy(value)


def applicable_fields(kind):
    return {key: label for key, label in GROUPS.items() if field(DEFAULT_VISUAL[kind], key)[0]
            and not (kind == "mute" and key.startswith("controls.") and key.endswith(".opacity"))}


def shared_visual(kind, raw, selected=None):
    canonical = canonical_visual(kind, raw)
    style = {}
    for path in applicable_fields(kind) if selected is None else selected:
        found, value = field(canonical, path)
        if found:
            if path == "backgroundMode" and value in ("cover", "blur"):
                continue
            put(style, path, value)
    return style


def patch_for_theme(kind, theme, overrides=()):
    patch = {}
    for path in applicable_fields(kind):
        if path in overrides:
            continue
        found, value = field(theme, path)
        if found:
            if path == "backgroundMode" and value == "image" and kind not in ("playpause", "like", "playlist", WIDE_KIND):
                value = "solid"  # Nos controles comuns, o PNG é uma camada sobre o fundo.
            put(patch, path, value)
    return patch


def compose_theme(kind, raw, theme, replace_cover, overrides=()):
    base = canonical_visual(kind, raw)
    patch = patch_for_theme(kind, theme, overrides)
    # A existência da capa e do modo imagem é particular do Play/Pause.
    if kind == "playpause":
        if base["backgroundMode"] == "cover" and not replace_cover:
            patch.pop("backgroundMode", None)
            patch.pop("background", None)
        elif "backgroundMode" in patch:
            # Os demais controles aceitam PNG sobre os três modos de fundo.
            patch["backgroundUsesMode"] = (patch["backgroundMode"] == "image"
                                           or not patch.get("background", {}).get("asset"))
        elif patch.get("background", {}).get("asset") and base["backgroundMode"] != "cover" and replace_cover:
            if "backgroundMode" not in overrides:
                patch.update(backgroundMode="image", backgroundUsesMode=True)
    if kind in ("like", "playlist", WIDE_KIND):
        if base["backgroundMode"] in ("cover", "blur") and not replace_cover:
            patch.pop("backgroundMode", None)
            patch.pop("background", None)
        elif "backgroundMode" not in patch and patch.get("background", {}).get("asset") and replace_cover:
            if "backgroundMode" not in overrides:
                patch["backgroundMode"] = "image"
    return merge(base, patch)


def resolve(settings, kind, theme):
    if (settings is None or not settings.visual_compatible or not settings.follow_theme
            or not theme["enabled"] or not theme["visual"]):
        return settings
    raw = settings.to_host().get("visual")
    resolved = compose_theme(kind, raw, theme["visual"], theme["replaceCover"], settings.theme_overrides)
    canonical = canonical_visual(kind, raw)
    if resolved == canonical:
        return settings
    if kind == WIDE_KIND:
        return replace(settings, wide_style=WideStyle.read(resolved))
    return replace(settings, appearance=Appearance.read(resolved, playpause=kind == "playpause", like=kind == "like",
                                                         playlist=kind == "playlist"),
                   control_visual=None if kind == "playpause" else ControlVisual.read(resolved, kind))


def profile(kind, settings, mode):
    require(kind in PERSONAL_ACTIONS and mode in MODES)
    require(isinstance(settings, dict))
    result = {"action": kind}
    if mode != "behavior":
        raw = settings.get("visual")
        canonical = canonical_visual(kind, raw)
        result["visual"] = canonical
    if mode != "visual":
        options = read_settings({"schemaVersion": 2, **{
            key: settings[key] for key in BEHAVIOR[kind] if key in settings
        }}, ACTION_PREFIX + kind) if BEHAVIOR[kind] else None
        result["behavior"] = options.options.to_host() if options else {}
    return result


def validate_profile(data, *, extensions=False):
    require(isinstance(data, dict) and (extensions or set(data) <= {"action", "visual", "behavior"}))
    source = data.get("action")
    require(isinstance(source, str) and source in PERSONAL_ACTIONS)
    require("visual" in data or "behavior" in data)
    if "visual" in data:
        visual = data["visual"]
        require(isinstance(visual, dict) and type(visual.get("schemaVersion")) is int
                and visual["schemaVersion"] == 1, "Versão da aparência incompatível.")
        validate_fields(visual, canonical_visual(source, visual), extensions)
    if "behavior" in data:
        validate_fields(data["behavior"], profile(source, data["behavior"], "behavior")["behavior"], extensions)
    return data


def compatibility(data, target, mode):
    require(mode in MODES and target in PERSONAL_ACTIONS)
    source = data["action"]
    ignored = []
    patch = {}

    def transfer(raw, schema, prefix):
        result = {}
        for key, value in raw.items():
            path = prefix + key
            if key not in schema:
                ignored.append(path)
            elif isinstance(value, dict):
                result[key] = transfer(value, schema[key], path + ".")
            else:
                result[key] = value
        return result

    if "visual" in data and mode != "behavior":
        style = data["visual"]
        allowed = DEFAULT_VISUAL[target]
        if source != target:
            allowed = {key: value for key, value in allowed.items() if key not in SEMANTIC}
            if "controls" in allowed:
                controls = {key: value for key, value in allowed["controls"].items()
                            if key not in ("volumeMode",) or {source, target} <= {"volumeup", "volumedown"}}
                for key in ("off", "on", "one"):
                    if key in controls and "mute" in (source, target):
                        controls.pop(key)
                    if key in controls:
                        controls[key] = {field: value for field, value in controls[key].items()
                                         if field != "text"
                                         and (field != "opacity" or target != "mute")}
                allowed["controls"] = controls
            if style.get("backgroundMode") not in (None, "solid", "transparent", "gradient"):
                allowed.pop("backgroundMode", None)
            if target == "playpause" and style.get("backgroundMode") in ("solid", "transparent", "gradient"):
                # Preserve a capa quando a origem usa outro tipo de ação.
                allowed.pop("backgroundMode", None)
        patch["visual"] = transfer(style, allowed, "visual.")
    if "behavior" in data and mode != "visual":
        allowed = BEHAVIOR[target] if source == target else {
            key: value for key, value in BEHAVIOR[target].items() if key == "volumeStep"}
        patch.update(transfer(data["behavior"], allowed, ""))
    return patch, sorted(ignored)


def asset_refs(value):
    if isinstance(value, dict):
        for key, item in value.items():
            if key == "asset" and isinstance(item, str) and len(item) == 64:
                yield item
            elif isinstance(item, dict):
                yield from asset_refs(item)


def validate_theme(raw, *, extensions=False):
    require(isinstance(raw, dict) and (extensions or set(raw) == {"enabled", "replaceCover", "visual"}))
    require(type(raw.get("enabled")) is bool and type(raw.get("replaceCover")) is bool)
    visual = raw.get("visual")
    require(isinstance(visual, dict))
    allowed = merge(shared_visual("playpause", {"schemaVersion": 1, "backgroundMode": "image"}),
                    shared_visual("repeat", None))
    allowed = merge(allowed, shared_visual("volumeup", None))
    canonical = {}
    for kind in PERSONAL_ACTIONS:
        compatible = patch_for_theme(kind, visual)
        normalized = shared_visual(kind, {"schemaVersion": 1, **compatible})
        for path in GROUPS:
            found, _ = field(compatible, path)
            if found:
                put(canonical, path, field(normalized, path)[1])
    if visual.get("backgroundMode") == "image":
        canonical["backgroundMode"] = "image"
    validate_fields(visual, merge(allowed, canonical), extensions)
    # Controle de intervalo e tipo vem dos normalizadores existentes.
    for path in GROUPS:
        present, value = field(visual, path)
        if present:
            found, expected = field(canonical, path)
            require(found)
            validate_fields({"value": value}, {"value": expected}, extensions)
    return raw
