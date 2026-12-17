"""Persistência do último volume anterior a zero para o Spotify local."""

import json
import logging
import math
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

LOG = logging.getLogger(__name__)


class VolumeMemory:
    def __init__(self, directory: Path) -> None:
        self.path = directory / "volume-spotify.json"

    @classmethod
    def local(cls):
        state_home = Path(os.environ.get("XDG_STATE_HOME", ""))
        if not state_home.is_absolute():
            state_home = Path.home() / ".local" / "state"
        return cls(state_home / "great-spotify")

    def _read_document(self) -> dict:
        try:
            with self.path.open(encoding="utf-8") as source:
                raw = source.read(1025)
            if len(raw) > 1024:
                return {}
            data = json.loads(raw)
        except FileNotFoundError:
            return {}
        except (OSError, UnicodeError, ValueError, RecursionError):
            LOG.warning("Não foi possível ler o volume memorizado do Spotify.")
            return {}
        return data if isinstance(data, dict) else {}

    def read(self) -> float | None:
        data = self._read_document()
        if type(data.get("version")) is int and data["version"] == 1:
            value = data.get("volume")
            if type(value) is float and math.isfinite(value) and value > 0:
                return value
        return None

    def write(self, volume: float) -> None:
        version = self._read_document().get("version")
        if type(version) is int and version > 1:
            LOG.warning("A versão do arquivo de volume memorizado é incompatível.")
            return
        staged = None
        try:
            self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            with NamedTemporaryFile(mode="w", encoding="utf-8", dir=self.path.parent, delete=False) as file:
                staged = Path(file.name)
                json.dump({"version": 1, "volume": volume}, file, allow_nan=False)
                file.flush()
                os.fsync(file.fileno())
            staged.replace(self.path)
        except OSError:
            LOG.warning("Não foi possível persistir o volume memorizado do Spotify.")
        finally:
            if staged is not None:
                try:
                    staged.unlink(missing_ok=True)
                except OSError:
                    LOG.warning("Não foi possível remover um arquivo temporário de volume.")
