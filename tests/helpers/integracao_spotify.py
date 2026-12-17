"""Contrato mínimo usado pelos testes de reprodução simulada."""

import time
from gi.repository import GLib


class Blocked(RuntimeError):
    pass


def require(condition, message):
    if not condition:
        raise AssertionError(message)


def wait_for(predicate, message, seconds=5):
    context = GLib.MainContext.default()
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        context.iteration(False)
        if predicate():
            return
        time.sleep(0.01)
    raise AssertionError(message)


class Spotify:
    def __init__(self):
        raise Blocked("Os testes usam apenas um player simulado.")
