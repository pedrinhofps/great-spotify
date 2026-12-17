"""Configuração pública separada e credenciais no Secret Service da sessão."""

from dataclasses import dataclass, field
import json
import math
import os
from pathlib import Path
import re
import tempfile
from threading import Thread
import time

import gi
from gi.repository import Gio, GLib

try:
    gi.require_version("Secret", "1")
    from gi.repository import Secret
except (ImportError, ValueError):
    Secret = None

CLIENT_ID = re.compile(r"[0-9a-fA-F]{32}")
BEARER_TEXT = re.compile(r"[A-Za-z0-9._~+/=\-]{1,8192}")
SCOPES = frozenset({"user-library-read", "user-library-modify", "playlist-read-private",
                    "playlist-read-collaborative", "user-read-playback-state", "user-modify-playback-state"})
MAX_LIFETIME = 86400
REFRESH_LIFETIME = 180 * 86400


def client_id(value):
    if isinstance(value, str):
        value = value.strip()
        if CLIENT_ID.fullmatch(value):
            return value
    return None


@dataclass(frozen=True, repr=False)
class Tokens:
    access: str = field(repr=False)
    refresh: str = field(repr=False)
    expires_at: float
    scopes: frozenset[str]
    authorized_at: float | None = None

    @classmethod
    def from_response(cls, value, now=time.time, previous=None):
        if not isinstance(value, dict) or str(value.get("token_type", "")).lower() != "bearer":
            return None
        access = value.get("access_token")
        refresh = value.get("refresh_token", previous.refresh if previous else None)
        lifetime = value.get("expires_in")
        scope = value.get("scope", " ".join(previous.scopes) if previous else "")
        if type(lifetime) is not int or not 0 < lifetime <= MAX_LIFETIME:
            return None
        issued = now()
        return cls._validated(access, refresh, issued + lifetime, scope,
                              previous.authorized_at if previous else issued)

    @classmethod
    def from_storage(cls, value, identifier):
        if not isinstance(value, dict) or value.get("client_id") != identifier:
            return None
        return cls._validated(value.get("access_token"), value.get("refresh_token"),
                              value.get("expires_at"), value.get("scope"), value.get("authorized_at"))

    @classmethod
    def _validated(cls, access, refresh, expiry, scope, authorized_at):
        if (not all(isinstance(v, str) and BEARER_TEXT.fullmatch(v) for v in (access, refresh))
                or type(expiry) not in (float, int) or not 0 < expiry < 1e12 or not math.isfinite(expiry)
                or not isinstance(scope, str) or len(scope) > 4096):
            return None
        authorization = authorized_at if type(authorized_at) in (int, float) and 0 < authorized_at < expiry else None
        return cls(access, refresh, expiry, frozenset(scope.split()) & SCOPES, authorization)

    def serialize(self, identifier):
        return json.dumps({"client_id": identifier, "access_token": self.access,
                           "refresh_token": self.refresh, "expires_at": self.expires_at,
                           "authorized_at": self.authorized_at,
                           "scope": " ".join(sorted(self.scopes))}, separators=(",", ":"))


@dataclass(frozen=True)
class ConnectionConfig:
    client_id: str = ""
    # Só restaurar quando a última gravação no cofre foi confirmada.
    restore: bool = False
    cleanup: bool = False


class ConnectionFile:
    def __init__(self, path=None):
        base = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
        self.path = path or base / "great-spotify" / "spotify-connection.json"

    @staticmethod
    def dispatch(operation, callback):
        def run():
            try:
                result, success = operation(), True
            except (OSError, ValueError, RecursionError):
                result, success = None, False

            def ready():
                callback(success, result)
                return GLib.SOURCE_REMOVE

            GLib.idle_add(ready)
        Thread(target=run, name="spotify-connection").start()

    def load(self):
        try:
            with os.fdopen(os.open(self.path, os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as source:
                content = source.read(1025)
            if len(content) > 1024:
                raise ValueError("Configuração de conexão inválida.")
            data = json.loads(content)
        except FileNotFoundError:
            return ConnectionConfig()
        if not isinstance(data, dict) or not (identifier := client_id(data.get("client_id"))):
            raise ValueError("Configuração de conexão inválida.")
        return ConnectionConfig(identifier, data.get("restore") is True, data.get("cleanup") is True)

    def save(self, config):
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        fd, temporary = tempfile.mkstemp(dir=self.path.parent, prefix=".spotify-connection.")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as file:
                json.dump({"client_id": config.client_id, "restore": config.restore,
                           "cleanup": config.cleanup}, file)
                file.flush()
                os.fsync(file.fileno())
            os.replace(temporary, self.path)
        finally:
            Path(temporary).unlink(missing_ok=True)


class SecretVault:
    """Uma entrada privativa do plugin. Compatível com KWallet via Secret Service."""

    def __init__(self, slot="local"):
        self.available = False
        self.attributes = {"installation": slot}
        self.schema = (Secret.Schema.new("io.github.pedrinhofps.greatspotify.oauth",
                       Secret.SchemaFlags.NONE, {"installation": Secret.SchemaAttributeType.STRING})
                       if Secret else None)

    def detect(self, callback):
        if self.schema is None:
            callback(False)
            return

        def bus_ready(_source, result):
            try:
                bus = Gio.bus_get_finish(result)
                bus.call("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus",
                         "NameHasOwner", GLib.Variant("(s)", ("org.freedesktop.secrets",)),
                         GLib.VariantType.new("(b)"), Gio.DBusCallFlags.NONE, 3000, None, owner_ready)
            except GLib.Error:
                callback(False)

        def owner_ready(bus, result):
            try:
                self.available = bus.call_finish(result).unpack()[0]
            except GLib.Error:
                self.available = False
            callback(self.available)

        Gio.bus_get(Gio.BusType.SESSION, None, bus_ready)

    def perform(self, operation, value, callback):
        if not self.available:
            callback(False, None)
            return
        cancel = Gio.Cancellable()
        timeout = GLib.timeout_add_seconds(8, lambda: (cancel.cancel(), GLib.SOURCE_REMOVE)[1])
        finish = getattr(Secret, f"password_{operation}_finish")
        start = getattr(Secret, f"password_{operation}")

        def ready(_source, result):
            timer = GLib.MainContext.default().find_source_by_id(timeout)
            if timer is not None:
                timer.destroy()
            try:
                answer = finish(result)
            except GLib.Error:
                callback(False, None)
            else:
                callback(True, answer)

        extra = (Secret.COLLECTION_DEFAULT, "Great Spotify · conexão Web API", value) if operation == "store" else ()
        start(self.schema, self.attributes, *extra, cancel, ready)
