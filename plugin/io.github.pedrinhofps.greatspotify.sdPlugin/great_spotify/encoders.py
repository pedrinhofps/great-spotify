"""Contrato de gestos D200X. Não cria ações nem dispara comandos de mídia."""
from copy import deepcopy
from dataclasses import dataclass

EVENTS = frozenset(("dialDown", "dialUp", "dialRotate"))
GESTURES = frozenset(("press", "release", "left", "right"))


def position(payload):
    coords = payload.get("coordinates")
    if payload.get("controller") != "Encoder" or not isinstance(coords, dict):
        return None
    col, row = coords.get("column"), coords.get("row")
    if type(col) is int and 0 <= col < 3 and type(row) is int and row == 0:
        return col
    return None


def valid(event, payload):
    if position(payload) is None:
        return False
    if event == "dialRotate":
        ticks = payload.get("ticks")
        return (type(ticks) is int and 0 < abs(ticks) <= 256
                and type(payload.get("pressed", False)) is bool)
    return event in EVENTS


@dataclass(frozen=True)
class Gesture:
    context: str
    device: str
    column: int
    action: str
    direction: str
    steps: int
    pressed: bool


@dataclass
class Encoder:
    device: str
    column: int
    pressed: bool = False

    def accept(self, packet):
        if (packet.device != self.device or not valid(packet.event, packet.payload)
                or position(packet.payload) != self.column):
            return None
        if packet.event == "dialRotate":
            ticks = packet.payload["ticks"]
            direction = "right" if ticks > 0 else "left"
            steps = abs(ticks)
        else:
            down = packet.event == "dialDown"
            if self.pressed == down:
                return None
            self.pressed = down
            direction = "press" if down else "release"
            steps = 1
        held = self.pressed or (packet.event == "dialRotate" and packet.payload.get("pressed") is True)
        return Gesture(packet.context, self.device, self.column, packet.action, direction, steps, held)


def experimental_manifest(manifest):
    result = deepcopy(manifest)
    for action in result["Actions"]:
        if not action["UUID"].endswith(".widekey") and "Encoder" not in action["Controllers"]:
            action["Controllers"].append("Encoder")
    if not any(a["UUID"].endswith(".encoder") for a in result["Actions"]):
        result["Actions"].append(dict(
            UUID=result["UUID"] + ".encoder", Name="Encoder do Spotify",
            Tooltip="Configure cada giro, a pressão e a soltura do encoder.",
            # Manter o UUID da 8G.2 para mapas existentes, fora do seletor.
            Controllers=["Encoder"], SupportedInMultiActions=False, VisibleInActionsList=False,
            PropertyInspectorPath="inspector.html", Icon="catalog/encoder",
            States=[dict(Image="icon", ShowTitle=False)],
        ))
    return result


class Routes:
    """Quatro escolhas independentes por contexto, fornecidas pelo adaptador."""
    def __init__(self, manifest, dispatch):
        self.allowed = {a["UUID"] for a in manifest["Actions"] if "Encoder" in a["Controllers"]
                        and not a["UUID"].endswith(".encoder")}
        self.dispatch = dispatch
        self.bindings = {}

    def bind(self, context, **actions):
        if not actions.keys() <= GESTURES or not set(actions.values()) <= self.allowed:
            raise ValueError("Gesto ou ação incompatível com encoder.")
        self.bindings[context] = actions

    def __call__(self, gesture):
        target = self.bindings.get(gesture.context, {}).get(gesture.direction)
        if target:
            self.dispatch(target, gesture)
