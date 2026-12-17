"""Persistência do tema, presets e catálogo, independente do perfil Taurilanzi."""

from contextlib import contextmanager
from copy import deepcopy
import fcntl
import json
import logging
import os
from pathlib import Path
import stat
from tempfile import NamedTemporaryFile

from .appearance import ASSET_ID
from .personalization import (MAX_DOCUMENT, VERSION, PersonalizationError, asset_refs, name,
                              require, strict_json, validate_profile, validate_theme)
from .visual_assets import AssetStore

LOG = logging.getLogger(__name__)
MAX_STATE = 512 * 1024
MAX_PRESETS = 48
DEFAULT_THEME = {"enabled": False, "replaceCover": False, "visual": {}}
BUILTINS = {
    "neutro": ("Escuro neutro", {}),
    "preto": ("Preto minimalista", {"backgroundColor": "#08090b", "radius": 0}),
    "midnight": ("Midnight", {"backgroundMode": "gradient", "backgroundColor": "#101528",
                              "gradientColor": "#283c64", "symbolColor": "#cbdcff"}),
    "purple": ("Purple", {"backgroundMode": "gradient", "backgroundColor": "#231931",
                          "gradientColor": "#503269", "symbolColor": "#ebd7ff"}),
    "mint": ("Mint", {"backgroundColor": "#142522", "symbolColor": "#95ead3",
                      "controls": {"indicatorColor": "#8de6c6", "barColor": "#8de6c6"}}),
    "claro": ("Claro minimalista", {"backgroundColor": "#e9edf0", "symbolColor": "#19262f",
                                   "textColor": "#19262f", "radius": 14}),
}


def defaults():
    return {
        "version": VERSION, "revision": 0, "theme": deepcopy(DEFAULT_THEME), "images": {},
        "presets": {
            key: {"name": label, "data": {"theme": {
                "enabled": True, "replaceCover": False,
                "visual": {"backgroundMode": "solid", "backgroundColor": "#141820", "radius": 24,
                           "symbolColor": "#f0f2f5", "textColor": "#f0f2f5", **visual},
            }}}
            for key, (label, visual) in BUILTINS.items()
        },
    }


def validate_preset_data(data, extensions=False):
    if isinstance(data, dict) and "theme" in data and (extensions or set(data) == {"theme"}):
        validate_theme(data["theme"], extensions=extensions)
    else:
        validate_profile(data, extensions=extensions)
        require("visual" in data and "behavior" not in data)
    return data


def read_state(raw):
    require(isinstance(raw, dict))
    version = raw.get("version")
    require(type(version) is int, "Versão do arquivo ausente ou inválida.")
    if version not in (0, VERSION):
        raise FutureStore("Versão da personalização incompatível. Use um plugin compatível com o arquivo.")
    if version == 0:
        seed = defaults()
        raw = {**seed, **raw, "version": VERSION}
        if isinstance(raw["theme"], dict):
            raw["theme"] = {**DEFAULT_THEME, **raw["theme"]}
    require(type(raw.get("revision")) is int and 0 <= raw["revision"] < 2**53 - 1)
    validate_theme(raw.get("theme"), extensions=True)
    presets = raw.get("presets")
    require(isinstance(presets, dict) and len(presets) <= MAX_PRESETS)
    for key, preset in presets.items():
        require(0 < len(key) <= 64 and isinstance(preset, dict))
        name(preset.get("name"))
        validate_preset_data(preset.get("data"), extensions=True)
    images = raw.get("images")
    require(isinstance(images, dict) and len(images) <= 128)
    for asset, item in images.items():
        require(ASSET_ID.fullmatch(asset) and isinstance(item, dict))
        name(item.get("name"))
        require(type(item.get("unissued", False)) is bool)
    return raw


class FutureStore(PersonalizationError):
    pass


def read_file(path, limit):
    with os.fdopen(os.open(path, os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as source:
        require(stat.S_ISREG(os.fstat(source.fileno()).st_mode))
        data = source.read(limit + 1)
    require(len(data) <= limit, "O arquivo excede o limite de tamanho.")
    return data.decode("utf-8")


class PersonalStore:
    def __init__(self, assets: AssetStore):
        self.assets = assets
        self.directory = assets.root.parent
        self.path = self.directory / "personalizacao.json"
        self.backup = self.directory / "personalizacao.anterior.json"
        self.data, self.status = self.load()
        self._recover_removals()

    def _recover_removals(self):
        if self.status == "incompatible" or self.assets.root.is_symlink():
            return
        if not any(self.assets.root.glob("*.removendo")):
            return
        try:
            with self.locked(), self.assets.locked():
                self.data, self.status = self.load()
                for pending in self.assets.root.glob("*.removendo"):
                    asset = pending.stem
                    if (not ASSET_ID.fullmatch(asset) or not stat.S_ISREG(pending.lstat().st_mode)
                            or self.status == "incompatible"):
                        continue
                    original = pending.with_suffix(".png")
                    if original.exists() or original.is_symlink():
                        continue
                    if self.status != "ok" or asset in self.data["images"]:
                        pending.replace(original)
                    else:
                        pending.unlink()
                self.assets.sync()
        except (OSError, PersonalizationError):
            LOG.warning("Não foi possível recuperar uma remoção interrompida.")

    def load(self):
        if self.directory.is_symlink():
            return defaults(), "incompatible"
        for path in (self.path, self.backup):
            try:
                raw = strict_json(read_file(path, MAX_STATE))
                return read_state(raw), "ok" if path == self.path else "backup"
            except FutureStore:
                return defaults(), "incompatible"
            except (FileNotFoundError, OSError, ValueError, RecursionError):
                continue
        return defaults(), "invalid" if self.path.exists() or self.backup.exists() else "ok"

    @contextmanager
    def locked(self):
        self.directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        require(not self.directory.is_symlink(), "Diretório de personalização inválido.")
        lock = os.open(self.directory / ".personalizacao.lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
        with os.fdopen(lock, "wb") as handle:
            fcntl.flock(handle, fcntl.LOCK_EX)
            yield

    def _write(self, path: Path, data: bytes):
        with NamedTemporaryFile(dir=self.directory, delete=False) as staged:
            temporary = Path(staged.name)
            try:
                staged.write(data)
                staged.flush()
                os.fsync(staged.fileno())
                temporary.replace(path)
            finally:
                temporary.unlink(missing_ok=True)

    @staticmethod
    def _encode(data):
        encoded = json.dumps(data, ensure_ascii=False, allow_nan=False, indent=2).encode()
        require(len(encoded) <= MAX_STATE, "O armazenamento de personalização atingiu o limite.")
        return encoded

    def commit(self, revision, change, *, images=None, remove=None, issued=()):
        with self.locked():
            old, status = self.load()
            require(status != "incompatible", "Arquivo de personalização incompatível. Alterações bloqueadas.")
            require(type(revision) is int and old["revision"] == revision,
                    "A personalização mudou em outro inspector. Revise e tente novamente.")
            new = deepcopy(old)
            change(new)
            new["revision"] += 1
            encoded = self._encode(read_state(new))
            previous = self._encode(old)
            with self.assets.install(images or {}):
                if remove:
                    require(self.deletable(old, remove), "O uso desta imagem é confirmado ou incerto.")
                # O marcador antecede a exposição ao host e não depende do backup do catálogo.
                self.assets.mark_issued(issued)
                with self.assets.staged_removal(remove):
                    if status == "ok":
                        self._write(self.backup, previous)
                    self._write(self.path, encoded)
            self.data, self.status = new, "ok"
            try:
                fd = os.open(self.directory, os.O_DIRECTORY | os.O_NOFOLLOW)
                try:
                    os.fsync(fd)
                finally:
                    os.close(fd)
            except OSError:
                LOG.warning("Não foi possível sincronizar o diretório de personalização.")
            return new

    def deletable(self, data, asset):
        return (data["images"].get(asset, {}).get("unissued") is True
                and not self.assets.was_issued(asset)
                and asset not in self.references(data))

    @staticmethod
    def references(data):
        return set(asset_refs(data["theme"])) | set(asset_refs(data["presets"]))

    def list(self, active=()):
        inventory = self.assets.inventory()
        used = self.references(self.data)
        return {
            "revision": self.data["revision"], "status": self.status,
            "images": [{"id": asset, "name": self.data["images"].get(asset, {}).get("name", f"Imagem {asset[:8]}"),
                        "size": size, "usage": ("active" if asset in active else "shared" if asset in used
                                                else "free" if self.deletable(self.data, asset) else "unknown")}
                       for asset, size in sorted(inventory.items())],
            "bytes": sum(inventory.values()),
        }


def document(text, assets):
    """Lê e valida um pacote inteiro antes de instalar qualquer imagem."""
    from base64 import b64decode
    from .personalization import FORMAT
    from .visual_assets import MAX_CANONICAL

    require(isinstance(text, str) and len(text) <= MAX_DOCUMENT
            and len(text.encode()) <= MAX_DOCUMENT, "O JSON excede o limite de 640 KiB.")
    try:
        raw = strict_json(text)
    except (ValueError, RecursionError) as error:
        raise PersonalizationError("JSON inválido ou com campos duplicados.") from error
    require(isinstance(raw, dict) and raw.get("format") == FORMAT, "Formato JSON desconhecido.")
    version = raw.get("version")
    require(type(version) is int and version in (0, VERSION), "Versão do JSON incompatível.")
    if version == 0 and "images" not in raw:
        raw["images"] = {}
    require(set(raw) == {"format", "version", "kind", "data", "images"})
    kind, data, embedded = raw["kind"], raw["data"], raw["images"]
    if kind in ("appearance", "action"):
        validate_profile(data)
        require("visual" in data and (("behavior" in data) == (kind == "action")))
    elif kind == "theme":
        validate_theme(data)
    elif kind == "preset":
        require(isinstance(data, dict) and set(data) == {"name", "data"})
        name(data["name"])
        validate_preset_data(data["data"])
    else:
        raise PersonalizationError("Tipo de configuração desconhecido.")
    refs = set(asset_refs(data))
    require(isinstance(embedded, dict) and set(embedded) <= refs)
    images = {}
    for asset in refs:
        require(ASSET_ID.fullmatch(asset))
        if asset not in embedded:
            require(version == 0 and assets.get(asset) is not None,
                    "O JSON não inclui uma imagem referenciada.")
            continue
        encoded = embedded[asset]
        require(isinstance(encoded, str) and len(encoded) <= 4 * ((MAX_CANONICAL + 2) // 3))
        try:
            png = b64decode(encoded, validate=True)
        except ValueError as error:
            raise PersonalizationError("Imagem Base64 inválida.") from error
        assets.validate_png(asset, png)
        images[asset] = png
    return kind, data, images


def export_document(kind, data, assets):
    from base64 import b64encode
    from .personalization import DEFAULT_VISUAL, FORMAT, GROUPS, field, put

    def clean_theme(theme):
        visual = {}
        for key in GROUPS:
            found, value = field(theme["visual"], key)
            if found:
                if key == "background":
                    value = {item: prop for item, prop in value.items()
                             if item in DEFAULT_VISUAL["next"]["background"]}
                put(visual, key, value)
        return {"enabled": theme["enabled"], "replaceCover": theme["replaceCover"], "visual": visual}

    if kind == "theme":
        data = clean_theme(data)
    elif kind == "preset" and "theme" in data["data"]:
        data = {"name": data["name"], "data": {"theme": clean_theme(data["data"]["theme"])}}
    elif kind == "preset":
        from .personalization import profile
        selection = data["data"]
        data = {"name": data["name"], "data": profile(selection["action"], selection, "visual")}

    try:
        images = {asset: b64encode(assets.read_png(asset)).decode("ascii") for asset in set(asset_refs(data))}
    except OSError as error:
        raise PersonalizationError("Uma imagem referenciada está ausente na biblioteca.") from error
    result = json.dumps({"format": FORMAT, "version": VERSION, "kind": kind, "data": data, "images": images},
                        ensure_ascii=False, indent=2)
    # Garante que o próprio exportador só produz documentos importáveis.
    document(result, assets)
    return result
