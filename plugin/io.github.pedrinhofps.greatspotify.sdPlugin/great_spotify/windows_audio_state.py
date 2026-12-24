"""Identidade de áudio local. Sem dependência de GSMTC ou do player da Wide."""
from dataclasses import dataclass
from pathlib import PureWindowsPath

STORE = "SpotifyAB.SpotifyMusic_zpdnekdrzrea0"


def spotify_image(path, family, roaming):
    image = PureWindowsPath(path)
    if not image.is_absolute() or image.name.lower() != "spotify.exe":
        return None
    if family:
        if family.casefold() == STORE.casefold():
            return "store"
    elif roaming and image == PureWindowsPath(roaming) / "Spotify" / "Spotify.exe":
        return "desktop"
    return None


@dataclass(frozen=True)
class Target:
    output: str
    instance: str
    session: str
    pid: int
    created: int
    client: str
    group: bytes


@dataclass(frozen=True)
class Sample:
    target: Target
    level: float
    muted: bool


def select(candidates):
    """O GUID de grupo do Sndvol não identifica um ISimpleAudioVolume."""
    active = {key for key, state in candidates.items() if state == 1}
    pool = active or {key for key, state in candidates.items() if state == 0}
    return next(iter(pool)) if len(pool) == 1 else None
