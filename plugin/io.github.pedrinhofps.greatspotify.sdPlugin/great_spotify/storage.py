"""Arquivos da aplicação. O cofre não armazena segredos por esta interface."""
from contextlib import contextmanager
import os
from pathlib import Path
import stat


def directory(kind: str) -> Path:
    defaults = {"data": ".local/share", "state": ".local/state", "config": ".config", "cache": ".cache"}
    if kind not in defaults:
        raise ValueError("Categoria de armazenamento desconhecida.")
    if os.name == "nt":
        base = Path(os.environ.get("LOCALAPPDATA", ""))
        if not base.is_absolute():
            raise OSError("LocalAppData indisponível.")
        return base / "Great Spotify" / kind
    base = Path(os.environ.get(f"XDG_{kind.upper()}_HOME", ""))
    return (base if base.is_absolute() else Path.home() / defaults[kind]) / "great-spotify"


def check_path(path: Path):
    if os.name == "nt":
        for item in (path, *path.parents):
            try:
                if item.lstat().st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT:
                    raise OSError("Ponto de nova análise não permitido.")
            except FileNotFoundError:
                continue


def read_binary(path: Path):
    check_path(path)
    flags = os.O_BINARY if os.name == "nt" else os.O_NOFOLLOW | os.O_NONBLOCK
    return os.fdopen(os.open(path, flags | os.O_RDONLY), "rb")


@contextmanager
def locked(path: Path):
    check_path(path)
    flags = os.O_CREAT | os.O_RDWR
    if os.name != "nt":
        flags |= os.O_NOFOLLOW
    with os.fdopen(os.open(path, flags, 0o600), "r+b") as handle:
        if os.name == "nt":
            import msvcrt
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            try:
                yield
            finally:
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl
            fcntl.flock(handle, fcntl.LOCK_EX)
            yield


def sync_directory(root: Path):
    # No Windows cada temporário já foi sincronizado e fechado antes da troca.
    if os.name != "nt":
        fd = os.open(root, os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


def atomic_bytes(path: Path, data: bytes):
    from tempfile import NamedTemporaryFile
    check_path(path)
    with NamedTemporaryFile(dir=path.parent, delete=False) as staged:
        temporary = Path(staged.name)
        try:
            staged.write(data)
            staged.flush()
            os.fsync(staged.fileno())
            staged.close()
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)
