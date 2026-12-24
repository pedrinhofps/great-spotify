"""Mensagens do dialeto .sdPlugin observadas no Taurilanzi."""

import base64
import json
from dataclasses import dataclass

from . import encoders

MAX_PACKET_BYTES = 2 * 1024 * 1024
MAX_ID_LENGTH = 512
EVENTS = encoders.EVENTS | frozenset({
    "willAppear",
    "willDisappear",
    "didReceiveSettings",
    "propertyInspectorDidAppear",
    "propertyInspectorDidDisappear",
    "keyDown",
    "keyUp",
    "sendToPlugin",
})
DEVICE_EVENTS = frozenset({"deviceDidConnect", "deviceDidDisconnect"})


def valid_id(value: object) -> bool:
    return (
        isinstance(value, str)
        and 0 < len(value) <= MAX_ID_LENGTH
        and not value.isspace()
        and not any(ord(char) < 32 or 127 <= ord(char) <= 159 or 0xD800 <= ord(char) <= 0xDFFF for char in value)
    )


@dataclass(frozen=True)
class Packet:
    event: str
    context: str
    action: str | None
    payload: dict
    device: str | None = None


def reject_constant(_value: str) -> None:
    raise ValueError("Número inválido em JSON")


def decode(data: bytes) -> Packet | None:
    if len(data) > MAX_PACKET_BYTES:
        return None
    try:
        message = json.loads(data.decode("utf-8"), parse_constant=reject_constant)
    except (ValueError, RecursionError):
        return None
    if not isinstance(message, dict):
        return None
    event = message.get("event")
    device = message.get("device")
    if isinstance(event, str) and event in DEVICE_EVENTS:
        info = message.get("deviceInfo", {})
        if valid_id(device) and isinstance(info, dict):
            return Packet(event, "", None, info, device)
        return None
    context = message.get("context")
    action = message.get("action")
    payload = message.get("payload", {})
    if not isinstance(event, str) or event not in EVENTS or not valid_id(context):
        return None
    if ("action" in message and not valid_id(action)) or not isinstance(payload, dict):
        return None
    if event in encoders.EVENTS and not (valid_id(device) and valid_id(action) and encoders.valid(event, payload)):
        return None
    if event in ("willAppear", "didReceiveSettings"):
        if ("settings" in payload or event == "didReceiveSettings") and not isinstance(payload.get("settings"), dict):
            return None
    return Packet(event, context, action, payload, device if valid_id(device) else None)


def register_message(uuid: str) -> dict:
    return {"event": "registerPlugin", "uuid": uuid}


def context_message(event: str, context: str, payload: dict) -> dict:
    return {"event": event, "context": context, "payload": payload}


def png_uri(png: bytes) -> str:
    return "data:image/png;base64," + base64.b64encode(png).decode("ascii")


def image_message(context: str, png: bytes) -> dict:
    return context_message("setImage", context, {"image": png_uri(png), "target": 0})
