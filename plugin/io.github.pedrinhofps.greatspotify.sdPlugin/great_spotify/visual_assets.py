"""Importação local e cache de imagens estáticas, com limites antes da decodificação."""

from __future__ import annotations

import fcntl
import os
import re
import stat
from contextlib import contextmanager
from functools import lru_cache
from hashlib import sha256
from io import BytesIO
import logging
from pathlib import Path
from struct import unpack_from
from tempfile import NamedTemporaryFile
from xml.etree import ElementTree as XML

import cairo
import gi

from .appearance import ASSET_ID

gi.require_version("Gdk", "3.0")
gi.require_version("GdkPixbuf", "2.0")
gi.require_version("Rsvg", "2.0")
gi.require_foreign("cairo")
from gi.repository import Gdk, GdkPixbuf, GLib, Rsvg

LOG = logging.getLogger(__name__)
MAX_INPUT = 4 * 1024 * 1024
MAX_UPLOAD = 768 * 1024
MAX_EDGE = 8192
MAX_PIXELS = 8_000_000
ASSET_EDGE = 512
MAX_CANONICAL = 2 * 1024 * 1024
STORAGE_MAX = 24 * 1024 * 1024
STORAGE_FILES = 128
PNG = b"\x89PNG\r\n\x1a\n"
SVG_NS = "{http://www.w3.org/2000/svg}"
SVG_ELEMENTS = {
    "svg": {"viewBox", "width", "height"},
    "g": set(),
    "path": {"d"},
    "rect": {"x", "y", "width", "height", "rx", "ry"},
    "circle": {"cx", "cy", "r"},
    "ellipse": {"cx", "cy", "rx", "ry"},
    "line": {"x1", "x2", "y1", "y2"},
    "polyline": {"points"},
    "polygon": {"points"},
    "defs": set(),
    "linearGradient": {"x1", "y1", "x2", "y2", "gradientUnits", "gradientTransform"},
    "radialGradient": {"cx", "cy", "r", "fx", "fy", "gradientUnits", "gradientTransform"},
    "stop": {"offset", "stop-color", "stop-opacity"},
    "title": set(),
    "desc": set(),
}
PRESENTATION = {"fill", "fill-opacity", "fill-rule", "stroke", "stroke-width", "stroke-opacity",
                "stroke-linecap", "stroke-linejoin", "opacity", "transform", "id"}
SVG_ID = re.compile(r"[A-Za-z_][A-Za-z0-9_.-]{0,63}")
PAINT = re.compile(r"#[0-9a-fA-F]{3,8}|[A-Za-z]{1,24}")
REF = re.compile(r"url\(#([A-Za-z_][A-Za-z0-9_.-]{0,63})\)")
NUMBER = re.compile(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?")
TRANSFORM = re.compile(r"(?:(?:matrix|translate|scale|rotate|skewX|skewY)\s*\([-+eE0-9.,\s]+\)\s*,?\s*)+")


class InvalidImage(ValueError):
    pass


def _limits(width: int, height: int) -> None:
    if not 0 < min(width, height) or max(width, height) > MAX_EDGE or width * height > MAX_PIXELS:
        raise InvalidImage("A imagem excede o limite de dimensões ou de pixels.")


def _jpeg_size(data: bytes) -> tuple[int, int]:
    # A leitura antecipada do SOF segue artwork.py do MPRIS Now Playing (MIT).
    offset = 2
    while offset < len(data) and data[offset] == 255:
        while offset < len(data) and data[offset] == 255:
            offset += 1
        if offset + 3 > len(data):
            break
        marker = data[offset]
        size = unpack_from(">H", data, offset + 1)[0]
        if size < 2 or offset + 1 + size > len(data) or marker in (0xDA, 0xD9):
            break
        if marker in (0xC0, 0xC1, 0xC2) and size >= 8:
            height, width = unpack_from(">HH", data, offset + 4)
            return width, height
        offset += 1 + size
    raise InvalidImage("Cabeçalho JPG inválido ou variante não suportada.")


def _webp_frame(chunk: bytes, header: bytes) -> tuple[int, int]:
    if chunk == b"VP8 " and len(header) >= 10 and header[3:6] == b"\x9d\x01\x2a":
        return tuple(item & 0x3fff for item in unpack_from("<HH", header, 6))
    if chunk == b"VP8L" and len(header) >= 5 and header[0] == 0x2f:
        bits = int.from_bytes(header[1:5], "little")
        return (bits & 0x3fff) + 1, ((bits >> 14) & 0x3fff) + 1
    raise InvalidImage("Cabeçalho WebP inválido.")


def _webp_size(data: bytes) -> tuple[int, int]:
    if unpack_from("<I", data, 4)[0] != len(data) - 8:
        raise InvalidImage("Tamanho RIFF inválido.")
    offset = 12
    canvas = frame = None
    while offset + 8 <= len(data):
        chunk, length = unpack_from("<4sI", data, offset)
        start = offset + 8
        offset = start + length + length % 2
        if offset > len(data):
            raise InvalidImage("Bloco WebP truncado.")
        header = data[start:start + min(length, 10)]
        if chunk in (b"ANIM", b"ANMF"):
            raise InvalidImage("Imagens animadas estão indisponíveis.")
        if chunk == b"VP8X":
            if start != 20 or length != 10 or header[0] & 0x02:
                raise InvalidImage("Cabeçalho WebP inválido ou animado.")
            canvas = tuple(1 + int.from_bytes(header[i:i + 3], "little") for i in (4, 7))
        if chunk in (b"VP8 ", b"VP8L"):
            if frame is not None:
                raise InvalidImage("A imagem WebP contém mais de um quadro.")
            frame = _webp_frame(chunk, header)
    if offset != len(data) or frame is None or (canvas is not None and frame != canvas):
        raise InvalidImage("Dimensões do quadro WebP inconsistentes.")
    return frame


def _png_pixels(data: bytes) -> bytes:
    # Conserva os blocos de pixels e a transparência. Metadados comprimidos não
    # chegam ao decodificador e um PNG animado não é importado como estático.
    output = bytearray(PNG)
    offset = len(PNG)
    while offset + 12 <= len(data):
        length, chunk = unpack_from(">I4s", data, offset)
        end = offset + 12 + length
        if end > len(data):
            break
        if chunk in (b"acTL", b"fcTL", b"fdAT"):
            raise InvalidImage("Imagens animadas estão indisponíveis.")
        if chunk in (b"IHDR", b"PLTE", b"IDAT", b"IEND", b"tRNS"):
            output.extend(data[offset:end])
        elif not chunk[0] & 0x20:
            raise InvalidImage("O PNG contém um bloco crítico desconhecido.")
        if chunk == b"IEND" and length == 0 and end == len(data):
            return bytes(output)
        offset = end
    raise InvalidImage("O PNG está truncado ou contém dados após o fim da imagem.")


def _raster_dimensions(data: bytes) -> tuple[str, int, int]:
    if data.startswith(PNG) and len(data) >= 33 and data[8:16] == b"\x00\x00\x00\x0dIHDR":
        return "png", *unpack_from(">II", data, 16)
    if data.startswith(b"\xff\xd8"):
        return "jpeg", *_jpeg_size(data)
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp", *_webp_size(data)
    raise InvalidImage("Use uma imagem PNG, JPG, WebP ou SVG estática.")


def _safe_svg(data: bytes) -> tuple[bytes, int, int]:
    if len(data) > 128 * 1024:
        raise InvalidImage("O SVG excede o limite de tamanho.")
    text = data.decode("utf-8-sig")
    if "<!" in text:
        raise InvalidImage("Declarações XML e entidades não são permitidas no SVG.")
    root = XML.fromstring(text)
    if root.tag != SVG_NS + "svg":
        raise InvalidImage("O arquivo não é um SVG com namespace reconhecido.")
    refs = set()
    ids = set()
    gradients = set()
    nodes = [(root, 1)]
    for index, (element, depth) in enumerate(nodes):
        tag = element.tag.removeprefix(SVG_NS)
        allowed = SVG_ELEMENTS.get(tag)
        if (index >= 512 or depth > 20 or not element.tag.startswith(SVG_NS)
                or allowed is None or (tag == "svg" and element is not root)):
            raise InvalidImage("O SVG contém elementos não permitidos ou complexidade excessiva.")
        nodes.extend((child, depth + 1) for child in element)
        for attr, value in element.attrib.items():
            if attr not in allowed and attr not in PRESENTATION:
                raise InvalidImage("Atributo SVG não permitido.")
            if attr == "id":
                valid = SVG_ID.fullmatch(value) and value not in ids
                ids.add(value)
                if tag in ("linearGradient", "radialGradient"):
                    gradients.add(value)
            elif attr in ("fill", "stroke", "stop-color"):
                ref = REF.fullmatch(value) if attr != "stop-color" else None
                if ref:
                    refs.add(ref[1])
                valid = ref or PAINT.fullmatch(value)
            elif attr in ("fill-rule", "stroke-linecap", "stroke-linejoin", "gradientUnits"):
                valid = value in {"evenodd", "nonzero", "butt", "round", "square", "miter", "bevel",
                                  "userSpaceOnUse", "objectBoundingBox"}
            else:
                if len(value) > (24_000 if attr in ("d", "points") else 512):
                    raise InvalidImage("Atributo SVG longo demais.")
                numbers = NUMBER.findall(value)
                rest = NUMBER.sub("", value)
                valid = len(numbers) <= 4096 and all(
                    abs(float(number)) <= 32768 for number in numbers
                )
                if attr in ("transform", "gradientTransform"):
                    valid = valid and TRANSFORM.fullmatch(value)
                elif attr == "d":
                    valid = valid and re.fullmatch(r"[MmZzLlHhVvCcSsQqTtAa,\s]*", rest)
                else:
                    valid = valid and re.fullmatch(r"[,\s%]*", rest)
            if not valid:
                raise InvalidImage("Valor SVG não permitido.")
    if not refs <= gradients:
        raise InvalidImage("O SVG referencia recursos fora de seus gradientes locais.")

    # Dimensões unitárias ou viewBox. Sem tamanho intrínseco, a escala usa o viewBox.
    box = root.get("viewBox")
    if box:
        parts = NUMBER.findall(box)
        if len(parts) != 4:
            raise InvalidImage("viewBox inválido no SVG.")
        _, _, w, h = map(float, parts)
    else:
        w, h = 0, 0
    w = _svg_edge(root.get("width"), w)
    h = _svg_edge(root.get("height"), h)
    _limits(w, h)
    return XML.tostring(root, encoding="utf-8"), w, h


def _svg_edge(value: str | None, fallback: float) -> int:
    if value and NUMBER.fullmatch(value.strip()):
        fallback = float(value)
    if not 0 < fallback <= MAX_EDGE:
        raise InvalidImage("Informe dimensões ou viewBox válidos no SVG.")
    return max(1, round(fallback))


def _small_dimensions(width: int, height: int) -> tuple[int, int]:
    scale = min(1, ASSET_EDGE / max(width, height))
    return max(1, round(width * scale)), max(1, round(height * scale))


def svg_surface(safe_svg: bytes, width: int, height: int) -> cairo.ImageSurface:
    image = cairo.ImageSurface(cairo.FORMAT_ARGB32, width, height)
    handle = Rsvg.Handle.new_from_data(safe_svg)
    viewport = Rsvg.Rectangle()
    viewport.width, viewport.height = width, height
    if not handle.render_document(cairo.Context(image), viewport):
        raise InvalidImage("Não foi possível renderizar o SVG.")
    return image


def decode_image(data: bytes) -> cairo.ImageSurface:
    if not 0 < len(data) <= MAX_INPUT:
        raise InvalidImage("O tamanho do arquivo está fora do limite de 4 MiB.")
    try:
        if data.lstrip().startswith((b"<", b"\xef\xbb\xbf")):
            svg, width, height = _safe_svg(data)
            return svg_surface(svg, *_small_dimensions(width, height))
        kind, width, height = _raster_dimensions(data)
        _limits(width, height)
        if kind == "png":
            data = _png_pixels(data)
        target = _small_dimensions(width, height)
        loader = GdkPixbuf.PixbufLoader.new_with_type(kind)
        loader.connect("size-prepared", lambda source, _w, _h: source.set_size(*target))
        try:
            loader.write(data)
        finally:
            loader.close()
        pixbuf = loader.get_pixbuf()
        if pixbuf is None:
            raise InvalidImage("O decodificador não retornou uma imagem.")
        source_width, source_height = pixbuf.get_width(), pixbuf.get_height()
        _limits(source_width, source_height)
        image = cairo.ImageSurface(cairo.FORMAT_ARGB32, *target)
        cr = cairo.Context(image)
        cr.scale(target[0] / source_width, target[1] / source_height)
        Gdk.cairo_set_source_pixbuf(cr, pixbuf, 0, 0)
        cr.paint()
        return image
    except (GLib.Error, XML.ParseError, UnicodeError, cairo.Error) as error:
        raise InvalidImage("Arquivo inválido ou não suportado pelo decodificador.") from error


def png_bytes(image: cairo.ImageSurface) -> bytes:
    output = BytesIO()
    image.write_to_png(output)
    return output.getvalue()


class AssetStore:
    def __init__(self, root: Path) -> None:
        self.root = root
        self._cached = lru_cache(maxsize=16)(self._read)

    @classmethod
    def local(cls) -> AssetStore:
        data = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share")
        if not data.is_absolute():
            data = Path.home() / ".local/share"
        return cls(data / "great-spotify" / "assets")

    @contextmanager
    def locked(self):
        self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
        if self.root.is_symlink():
            raise InvalidImage("O diretório de imagens não pode ser um link.")
        lock = os.open(self.root / ".lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
        with os.fdopen(lock, "wb") as handle:
            fcntl.flock(handle, fcntl.LOCK_EX)
            yield

    @staticmethod
    def canonical(data: bytes) -> tuple[str, bytes]:
        png = png_bytes(decode_image(data))
        return sha256(png).hexdigest(), png

    def inventory(self) -> dict[str, int]:
        if self.root.is_symlink():
            raise InvalidImage("O diretório de imagens não pode ser um link.")
        files = {}
        for path in self.root.glob("*.png"):
            info = path.lstat()
            if stat.S_ISREG(info.st_mode) and ASSET_ID.fullmatch(path.stem):
                files[path.stem] = info.st_size
        return files

    @contextmanager
    def install(self, images: dict[str, bytes]):
        """Instala o lote sob o lock do repositório e desfaz novos arquivos em caso de erro."""
        with self.locked():
            existing = self.inventory()
            added = []
            pending = {}
            for asset, png in images.items():
                destination = self.root / (asset + ".png")
                if asset in existing:
                    self.validate_png(asset, self.read_png(asset))
                elif destination.exists() or destination.is_symlink():
                    raise InvalidImage("A referência de imagem está ocupada por um arquivo inválido.")
                else:
                    pending[asset] = png
            if (len(existing) + len(pending) > STORAGE_FILES
                    or sum(existing.values()) + sum(map(len, pending.values())) > STORAGE_MAX):
                raise InvalidImage("O armazenamento local de imagens atingiu o limite.")
            try:
                for asset, png in pending.items():
                    destination = self.root / (asset + ".png")
                    with NamedTemporaryFile(dir=self.root, delete=False) as staging:
                        temporary = Path(staging.name)
                        try:
                            staging.write(png)
                            staging.flush()
                            os.fsync(staging.fileno())
                            temporary.replace(destination)
                            added.append(destination)
                        finally:
                            temporary.unlink(missing_ok=True)
                if added:
                    self.sync()
                yield
            except Exception:
                for destination in added:
                    destination.unlink(missing_ok=True)
                self._cached.cache_clear()
                raise

    def sync(self):
        fd = os.open(self.root, os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)

    def import_image(self, data: bytes) -> str:
        asset, canonical = self.canonical(data)
        with self.install({asset: canonical}):
            return asset

    def read_png(self, asset: str) -> bytes:
        if not isinstance(asset, str) or not ASSET_ID.fullmatch(asset) or self.root.is_symlink():
            raise InvalidImage("Referência de imagem inválida.")
        path = self.root / (asset + ".png")
        with os.fdopen(os.open(path, os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as source:
            if not stat.S_ISREG(os.fstat(source.fileno()).st_mode):
                raise InvalidImage("Referência de imagem inválida.")
            data = source.read(MAX_CANONICAL + 1)
        if len(data) > MAX_CANONICAL or sha256(data).hexdigest() != asset:
            raise InvalidImage("Imagem ausente ou alterada.")
        return data

    @staticmethod
    def validate_png(asset: str, data: bytes) -> cairo.ImageSurface:
        if len(data) > MAX_CANONICAL or sha256(data).hexdigest() != asset:
            raise InvalidImage("Imagem ausente ou alterada.")
        kind, width, height = _raster_dimensions(data)
        if kind != "png" or not 0 < min(width, height) or max(width, height) > ASSET_EDGE:
            raise InvalidImage("Imagem local inválida.")
        try:
            return cairo.ImageSurface.create_from_png(BytesIO(_png_pixels(data)))
        except cairo.Error as error:
            raise InvalidImage("O PNG incorporado está inválido.") from error

    def _read(self, asset: str) -> cairo.ImageSurface:
        return self.validate_png(asset, self.read_png(asset))

    def was_issued(self, asset: str) -> bool:
        return (self.root / (asset + ".issued")).exists()

    def mark_issued(self, assets) -> None:
        changed = False
        for asset in assets:
            if not ASSET_ID.fullmatch(asset):
                raise InvalidImage("Referência de imagem inválida.")
            self.read_png(asset)
            marker = self.root / (asset + ".issued")
            try:
                fd = os.open(marker, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600)
            except FileExistsError:
                continue
            os.close(fd)
            changed = True
        if changed:
            self.sync()

    @contextmanager
    def staged_removal(self, asset: str | None):
        """Move somente um arquivo comprovadamente livre, sob o lock do catálogo."""
        if asset is None:
            yield
            return
        self.read_png(asset)
        destination = self.root / (asset + ".png")
        staging = self.root / (asset + ".removendo")
        destination.replace(staging)
        try:
            yield
        except Exception:
            staging.replace(destination)
            raise
        else:
            self._cached.cache_clear()
            try:
                staging.unlink()
                self.sync()
            except OSError:
                LOG.warning("Não foi possível limpar o arquivo de imagem removido.")

    def get(self, asset: str) -> cairo.ImageSurface | None:
        if not isinstance(asset, str) or not ASSET_ID.fullmatch(asset):
            return None
        try:
            return self._cached(asset)
        except (OSError, InvalidImage, cairo.Error):
            return None
