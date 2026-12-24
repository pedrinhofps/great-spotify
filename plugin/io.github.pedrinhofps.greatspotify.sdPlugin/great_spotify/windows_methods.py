"""Um serviço por método em uso, sem substituição de destinos."""
from .mpris_state import MediaState


class Unavailable:
    available = False
    target_generation = -1
    state = MediaState()


class VolumeMethods:
    def __init__(self, mixer, internal=None):
        self.factories = {"internal": internal, "mixer": mixer}
        self.active = {}
        self.listeners = set()

    def subscribe_volume(self, notify):
        self.listeners.add(notify)
        return lambda: self.listeners.discard(notify)

    def provider(self, method):
        return self.active.get(method, Unavailable)

    def _notify(self):
        for notify in tuple(self.listeners):
            notify()

    def select(self, methods):
        for key in self.active.keys() - methods:
            self.active.pop(key).close()
        for key in methods - self.active.keys():
            create = self.factories.get(key)
            if create:
                service = self.active[key] = create()
                service.subscribe_volume(self._notify)
                service.start()

    def close(self):
        self.select(set())
        self.listeners.clear()
