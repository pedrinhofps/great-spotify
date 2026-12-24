"""Identificação conservadora de superfícies LCD no contrato Taurilanzi."""

from dataclasses import dataclass

from .protocol import Packet

MODELS = ("Ulanzi D200", "Ulanzi D200X")
# No D200(X), os índices quadrados vão de 0 a 12. O par (0, 0) também é
# produzido pelo fallback do protocolo e fica fora da identificação.
SQUARE_COORDINATES = frozenset((index % 5, index // 5) for index in range(1, 13))


def compatible_grid(info: dict) -> bool:
    size = info.get("size")
    return (type(info.get("type")) is int and info["type"] == 0
            and isinstance(size, dict) and type(size.get("columns")) is int and size["columns"] == 5
            and type(size.get("rows")) is int and size["rows"] == 3)


@dataclass(frozen=True)
class SquarePlacement:
    device: str
    coordinates: tuple[int, int]

    @classmethod
    def read(cls, packet: Packet) -> "SquarePlacement | None":
        data = packet.payload
        coordinates = data.get("coordinates")
        if packet.device is None or not isinstance(coordinates, dict):
            return None
        column, row = coordinates.get("column"), coordinates.get("row")
        if (type(column) is not int or type(row) is not int or (column, row) not in SQUARE_COORDINATES
                or data.get("controller") != "Keypad"
                or data.get("isInMultiAction", False) is not False
                or type(data.get("width")) is not int or data["width"] != 196
                or type(data.get("height")) is not int or data["height"] != 196):
            return None
        return cls(packet.device, (column, row))


@dataclass(frozen=True)
class WidePlacement:
    device: str

    @classmethod
    def read(cls, packet: Packet) -> "WidePlacement | None":
        # O índice LCD 13 corresponde a (3, 2) em ambos os modelos.
        data = packet.payload
        coordinates = data.get("coordinates")
        if packet.device is None or not isinstance(coordinates, dict):
            return None
        if (any(type(coordinates.get(axis)) is not int or coordinates[axis] != expected
                for axis, expected in (("column", 3), ("row", 2)))
                or data.get("controller") != "Keypad"
                or data.get("isInMultiAction", False) is not False
                or type(data.get("width")) is not int or data["width"] != 452
                or type(data.get("height")) is not int or data["height"] != 196):
            return None
        return cls(packet.device)
