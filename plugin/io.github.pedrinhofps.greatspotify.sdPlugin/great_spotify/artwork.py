"""Leitura assíncrona e cache de capas MPRIS. Adaptado do MPRIS Now Playing (MIT)."""

from __future__ import annotations

from collections import OrderedDict
from dataclasses import dataclass
import http.client
from ipaddress import ip_address
import os
from pathlib import Path
import re
import socket
import ssl
import stat
import threading
import time
from urllib.parse import unquote, urlsplit

import cairo
from gi.repository import Gio, GLib

from .visual_assets import MAX_INPUT, PNG, decode_image

from .services import ArtworkImage
from . import storage
from .spotify_models import spotify_artwork_url

LOCAL_NAME = re.compile(r"[A-Za-z0-9_-]{1,96}\.(?:png|jpe?g|webp)", re.IGNORECASE)
FIREFOX_NAME = re.compile(r"[0-9]{1,12}_[0-9]{1,12}\.png")
COVER_EDGE = 384
CACHE_COUNT = 8
LOAD_SECONDS = 5


@dataclass(frozen=True)
class ArtworkSource:
    address: str
    local: bool
    browser_cache: Path | None = None

    @property
    def intact(self) -> bool:
        return not self.local or self.browser_cache is not None


def cover_directory() -> Path:
    return storage.directory("cache") / "mpris-covers"


def _firefox_caches() -> tuple[Path, Path]:
    home = Path.home()
    config = Path(os.environ.get("XDG_CONFIG_HOME", ""))
    if not config.is_absolute():
        config = home / ".config"
    return (config / "mozilla/firefox/firefox-mpris", home / ".mozilla/firefox/firefox-mpris")


def cover_source(url: str, directory: Path) -> ArtworkSource | None:
    if not isinstance(url, str) or not 0 < len(url) < 2048 or any(ord(c) < 33 for c in url):
        return None
    if (address := spotify_artwork_url(url)):
        return ArtworkSource(address, False)
    try:
        parsed = urlsplit(url)
        if parsed.query or parsed.fragment or parsed.username is not None:
            return None
        if parsed.scheme == "file" and not parsed.netloc:
            raw = unquote(parsed.path, errors="strict")
            if os.name == "nt":
                if not re.match(r"^/[A-Za-z]:/", raw) or "\\" in raw:
                    return None
                raw = raw[1:]
            path = Path(raw)
            if path.parent == directory and LOCAL_NAME.fullmatch(path.name):
                return ArtworkSource(path.name, True)
            if os.name != "nt" and FIREFOX_NAME.fullmatch(path.name) and path.parent in _firefox_caches():
                return ArtworkSource(path.name, True, path.parent)
    except (ValueError, UnicodeError):
        pass
    return None


def _open_cover_directory(directory: Path) -> int:
    # Impede que a troca de qualquer componente por um link redirecione a leitura.
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    if not directory.is_absolute() or ".." in directory.parts:
        raise ValueError("Diretório de capas inválido.")
    fd = os.open(directory.anchor, flags)
    try:
        for component in directory.parts[1:]:
            child = os.open(component, flags, dir_fd=fd)
            os.close(fd)
            fd = child
        return fd
    except OSError:
        os.close(fd)
        raise


def _read_local(directory: Path, name: str) -> bytes:
    if os.name == "nt":
        if not directory.is_absolute() or ".." in directory.parts or not LOCAL_NAME.fullmatch(name):
            raise ValueError("Caminho local de capa inválido.")
        with storage.read_binary(directory / name) as source:
            info = os.fstat(source.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > MAX_INPUT:
                raise ValueError("Arquivo de capa fora do escopo permitido.")
            return source.read(MAX_INPUT + 1)
    directory_fd = _open_cover_directory(directory)
    try:
        if os.fstat(directory_fd).st_uid != os.getuid():
            raise ValueError("Diretório de capas fora do escopo permitido.")
        fd = os.open(name, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW, dir_fd=directory_fd)
        with os.fdopen(fd, "rb") as source:
            info = os.fstat(source.fileno())
            if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                    or info.st_nlink != 1 or info.st_size > MAX_INPUT):
                raise ValueError("Arquivo de capa fora do escopo permitido.")
            return source.read(MAX_INPUT + 1)
    finally:
        os.close(directory_fd)


class CoverConnection(http.client.HTTPSConnection):
    """Conecta ao endereço já verificado, mantendo o nome para validação TLS."""

    def __init__(self, host: str, address: str, cancellable: Gio.Cancellable) -> None:
        super().__init__(host, 443, timeout=LOAD_SECONDS, context=ssl.create_default_context())
        self.address = address
        self.cancel = cancellable
        self._wire = None

    def interrupt(self) -> None:
        if self._wire is not None:
            try:
                self._wire.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass

    def connect(self) -> None:
        self._wire = self.sock = socket.create_connection((self.address, 443), self.timeout)
        if self.cancel.is_cancelled():
            self.close()
            raise TimeoutError
        self._wire = self.sock = self._context.wrap_socket(self.sock, server_hostname=self.host, do_handshake_on_connect=False)
        if self.cancel.is_cancelled():
            self.interrupt()
            raise TimeoutError
        self.sock.do_handshake()


def _public_addresses(host: str, cancel: Gio.Cancellable) -> tuple[str, ...]:
    results = Gio.Resolver.get_default().lookup_by_name(host, cancel)
    addresses = tuple(ip_address(item.to_string()) for item in results)
    if not addresses or any(not address.is_global or address.is_multicast for address in addresses):
        raise ValueError("O destino da capa não é um endereço público.")
    return tuple(str(address) for address in sorted(addresses, key=lambda address: address.version))


def _read_https(address: str, cancel: Gio.Cancellable) -> bytes:
    url = urlsplit(address)
    last_error = None
    for destination in _public_addresses(url.hostname, cancel):
        if cancel.is_cancelled():
            break
        connection = CoverConnection(url.hostname, destination, cancel)
        token = cancel.connect(connection.interrupt)
        try:
            connection.request("GET", url.path, headers={"Accept": "image/png,image/jpeg,image/webp",
                                                         "Accept-Encoding": "identity"})
            with connection.getresponse() as response:
                kind = response.headers.get_content_type()
                encoding = response.headers.get("Content-Encoding", "identity")
                if (response.status != 200 or kind not in {"image/png", "image/jpeg", "image/webp"}
                        or encoding.lower() != "identity"
                        or (response.length is not None and response.length > MAX_INPUT)):
                    raise ValueError("Resposta de capa não aceita.")
                data = response.read(MAX_INPUT + 1)
                if len(data) > MAX_INPUT or cancel.is_cancelled():
                    raise ValueError("A capa excedeu o limite de tamanho ou tempo.")
                return data
        except OSError as error:
            last_error = error
        finally:
            cancel.disconnect(token)
            connection.close()
    raise OSError("Não foi possível carregar a capa.") from last_error


def decode_cover(data: bytes, *, intact=False) -> ArtworkImage:
    raster = data.startswith((PNG, b"\xff\xd8")) or data[:4] == b"RIFF" and data[8:12] == b"WEBP"
    if not raster:
        raise ValueError("Capa estática inválida ou cancelada.")
    image = decode_image(data)
    width, height = image.get_width(), image.get_height()
    if max(width, height) > COVER_EDGE:
        factor = COVER_EDGE / max(width, height)
        smaller = cairo.ImageSurface(cairo.FORMAT_ARGB32, max(1, round(width * factor)),
                                    max(1, round(height * factor)))
        cr = cairo.Context(smaller)
        cr.scale(smaller.get_width() / width, smaller.get_height() / height)
        cr.set_source_surface(image)
        cr.paint()
        image = smaller
    return ArtworkImage(image, intact=intact)


def load_artwork(source: ArtworkSource, directory: Path, cancel: Gio.Cancellable) -> ArtworkImage:
    deadline = threading.Timer(LOAD_SECONDS, cancel.cancel)
    deadline.daemon = True
    deadline.start()
    try:
        data = (_read_local(source.browser_cache or directory, source.address) if source.local
                else _read_https(source.address, cancel))
        if cancel.is_cancelled():
            raise ValueError("Capa cancelada.")
        return decode_cover(data, intact=source.intact)
    finally:
        deadline.cancel()


class CoverCache:
    """Cache limitado partilhado pelos carregadores GLib e asyncio."""

    def __init__(self):
        self._cache = OrderedDict()

    def _remember(self, source, art):
        self._cache[source] = (time.monotonic() + (600 if art else 20), art)
        self._cache.move_to_end(source)
        while len(self._cache) > CACHE_COUNT:
            self._cache.popitem(last=False)


class Artwork(CoverCache):
    """Um worker e um cache compartilhado por todas as demandas ativas."""

    def __init__(self, directory: Path | None = None, loader=load_artwork) -> None:
        self.directory = directory if directory is not None else cover_directory()
        self._load = loader
        self._wanted: tuple[ArtworkSource, ...] = ()
        self._primary = ""
        self._job: tuple[ArtworkSource, Gio.Cancellable] | None = None
        self._discard = False
        super().__init__()
        self.on_change = None

    def current(self, url: str | None = None) -> ArtworkImage | None:
        source = cover_source(self._primary if url is None else url, self.directory)
        cached = self._cache.get(source) if source in self._wanted else None
        return cached[1] if cached is not None else None

    def request(self, url: str = "", additional: tuple[str, ...] = ()) -> None:
        self._primary = url
        self._wanted = tuple(dict.fromkeys(
            source for item in (url, *additional) if (source := cover_source(item, self.directory))
        ))[:CACHE_COUNT]
        for source in self._cache.keys() - set(self._wanted):
            if source.intact:
                self._cache.pop(source)
        if self._job is not None and self._job[0] not in self._wanted:
            self._discard = True
            self._job[1].cancel()
        self._ensure_job()

    def _ensure_job(self) -> None:
        if self._job is not None:
            return
        now = time.monotonic()
        for source in self._wanted:
            cached = self._cache.get(source)
            if cached is None or cached[0] <= now:
                self._cache.pop(source, None)
                break
            self._cache.move_to_end(source)
        else:
            return
        cancel = Gio.Cancellable()
        self._job = (source, cancel)
        self._discard = False

        def worker():
            art = None
            try:
                art = self._load(source, self.directory, cancel)
            except (OSError, ValueError, http.client.HTTPException, GLib.Error, cairo.Error):
                pass
            GLib.idle_add(self._finish, source, cancel, art)

        threading.Thread(target=worker, name="great-spotify-artwork", daemon=True).start()

    def _finish(self, source: ArtworkSource, cancel: Gio.Cancellable, art: ArtworkImage | None) -> bool:
        self._job = None
        if source in self._wanted and not self._discard:
            art = None if cancel.is_cancelled() else art
            self._remember(source, art)
            if self.on_change is not None:
                self.on_change()
        self._ensure_job()
        return False
