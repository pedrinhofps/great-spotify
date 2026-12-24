"""Agendamento no laço da sessão. Um callback verdadeiro solicita repetição."""
import asyncio
from collections.abc import Callable
from typing import Protocol


class Scheduler(Protocol):
    def timeout_add(self, delay_ms: int, callback: Callable) -> object: ...
    def idle_add(self, callback: Callable) -> object: ...
    def source_remove(self, source: object) -> None: ...


class AsyncScheduler:
    def __init__(self):
        self.loop = asyncio.get_running_loop()
        self.handles = {}

    def timeout_add(self, delay_ms, callback):
        if delay_ms < 0:
            raise ValueError("Atraso negativo.")
        token = object()

        def fire():
            try:
                again = callback()
            except BaseException:
                self.handles.pop(token, None)
                raise
            if again and token in self.handles:
                self.handles[token] = self.loop.call_later(delay_ms / 1000, fire)
            else:
                self.handles.pop(token, None)

        self.handles[token] = self.loop.call_later(delay_ms / 1000, fire)
        return token

    def idle_add(self, callback):
        return self.timeout_add(0, callback)

    def source_remove(self, source):
        handle = self.handles.pop(source, None)
        if handle:
            handle.cancel()

    def close(self):
        for source in tuple(self.handles):
            self.source_remove(source)
