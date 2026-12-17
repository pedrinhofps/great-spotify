"""Uma posição recente por contexto, vinculada à conta autorizada."""

from hashlib import sha256
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile
import time

from .spotify_catalog import nonnegative, typed_uri

LIMIT = 32
RETENTION = 7 * 86400


class PlaylistMemory:
    def __init__(self, path, clock=time.time):
        self.path, self.clock = path, clock
        self.account = ""
        self.entries = {}
        self.writable = True

    @classmethod
    def local(cls):
        home = Path(os.environ.get("XDG_STATE_HOME", ""))
        if not home.is_absolute():
            home = Path.home() / ".local" / "state"
        return cls(home / "great-spotify" / "playlist-positions.json")

    def bind(self, account):
        key = sha256(account.encode()).hexdigest()
        if self.account == key:
            return
        self.account, self.entries = key, {}
        try:
            with self.path.open(encoding="utf-8") as stream:
                raw = json.loads(stream.read(16384))
        except (OSError, ValueError, RecursionError):
            return
        if not isinstance(raw, dict):
            return
        if raw.get("version") != 1:
            self.writable = False
            return
        entries = raw.get("positions")
        if raw.get("account") != key or not isinstance(entries, dict):
            self._save()
            return
        for context, point in list(entries.items())[:LIMIT]:
            if (typed_uri(context) and isinstance(point, list) and len(point) == 3
                    and typed_uri(point[0], "track") and nonnegative(point[1]) is not None
                    and type(point[2]) is int and self.clock() - RETENTION <= point[2] <= self.clock()):
                self.entries[context] = tuple(point)
        if len(self.entries) != len(entries):
            self._save()

    def get(self, context):
        point = self.entries.get(context)
        return point if point and self.clock() - point[2] <= RETENTION else None

    def observe(self, context, track, position):
        if not self.account or not typed_uri(track, "track") or nonnegative(position) is None:
            return
        old = self.get(context)
        if old and old[:2] == (track, position):
            return
        self.entries.pop(context, None)
        self.entries[context] = (track, position, int(self.clock()))
        self.entries = dict(list(self.entries.items())[-LIMIT:])
        self._save()

    def unbind(self):
        self.account, self.entries = "", {}

    def clear(self):
        self.unbind()
        try:
            self.path.unlink(missing_ok=True)
        except OSError:
            return False
        self.writable = True
        return True

    def _save(self):
        if not self.writable:
            return
        temp = None
        try:
            self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            with NamedTemporaryFile(mode="w", encoding="utf-8", dir=self.path.parent, delete=False) as stream:
                temp = Path(stream.name)
                entries = {uri: point for uri, point in self.entries.items() if self.get(uri) is not None}
                json.dump({"version": 1, "account": self.account, "positions": entries}, stream)
            temp.replace(self.path)
        except OSError:
            pass
        finally:
            if temp is not None:
                try:
                    temp.unlink(missing_ok=True)
                except OSError:
                    pass
