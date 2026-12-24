"""Limites e interpretação comum das respostas Spotify."""
from datetime import timezone
from email.utils import parsedate_to_datetime
import json
import time

HTTP_STATUS = {400: "invalid_request", 401: "unauthorized", 403: "forbidden",
               404: "not_found", 408: "timeout", 504: "timeout", 429: "rate_limited"}
MAX_RESPONSE = 1024 * 1024
MAX_TOKEN_RESPONSE = 32 * 1024


def retry_after(value, now=time.time):
    if not value:
        return None
    if value.isascii() and value.isdigit():
        return float(int(value)) if len(value) <= 12 else float("inf")
    try:
        instant = parsedate_to_datetime(value)
        if instant.tzinfo is None:
            instant = instant.replace(tzinfo=timezone.utc)
        return max(0.0, instant.timestamp() - now())
    except (TypeError, ValueError, OverflowError):
        return None


def cache_lifetime(value):
    lifetime = None
    for directive in (value or "").lower().split(","):
        name, _, argument = directive.strip().partition("=")
        if name in ("no-store", "no-cache"):
            return 0
        if name == "max-age":
            argument = argument.strip('"')
            if not argument.isascii() or not argument.isdigit() or len(argument) > 12:
                return 0
            age = int(argument)
            lifetime = age if lifetime is None else min(lifetime, age)
    return lifetime


def reject_constant(_value):
    raise ValueError("Constante JSON inválida.")


def decode_response(payload, content_type):
    if content_type.split(";", 1)[0].strip().lower() != "application/json":
        raise ValueError("Tipo de resposta inválido.")
    result = json.loads(payload.decode("utf-8"), parse_constant=reject_constant)
    if not isinstance(result, (dict, list)):
        raise ValueError("Formato de resposta inválido.")
    return result
