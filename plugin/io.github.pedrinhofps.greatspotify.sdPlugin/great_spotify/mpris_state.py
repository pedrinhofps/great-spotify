"""Estado MPRIS e posição monotônica, adaptados do MPRIS Now Playing (MIT)."""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from enum import Enum

ROOT = "org.mpris.MediaPlayer2"
PREFIX = ROOT + "."
PLAYER = ROOT + ".Player"
SPOTIFY = PREFIX + "spotify"
NO_TRACK = "/org/mpris/MediaPlayer2/TrackList/NoTrack"
MAX_TIME = (1 << 63) - 1
MIN_TIME = -(1 << 63)
OBJECT_PATH = re.compile(r"/(?:[A-Za-z0-9_]+(?:/[A-Za-z0-9_]+)*)?")

OPTIONAL_WRITES = {"Volume": "d", "Shuffle": "b", "LoopStatus": "s"}
CONTROL_FLAGS = {
    "Play": "CanPlay",
    "Pause": "CanPause",
    "Next": "CanGoNext",
    "Previous": "CanGoPrevious",
    "Seek": "CanSeek",
    "SetPosition": "CanSeek",
}
PROPERTIES = frozenset({
    "PlaybackStatus", "Metadata", "Position", "Rate", "CanControl",
    *CONTROL_FLAGS.values(), *OPTIONAL_WRITES,
})


class Playback(str, Enum):
    PLAYING = "tocando"
    PAUSED = "pausado"
    STOPPED = "parado"
    UNAVAILABLE = "indisponível"


class Loop(str, Enum):
    OFF = "None"
    ALL = "Playlist"
    ONE = "Track"


STATUSES = {"Playing": Playback.PLAYING, "Paused": Playback.PAUSED, "Stopped": Playback.STOPPED}
LOOPS = {mode.value: mode for mode in Loop}


def is_spotify(name: str) -> bool:
    return name == SPOTIFY or name.startswith(SPOTIFY + ".")


def _string(value: object) -> str:
    return value.strip()[:8192] if isinstance(value, str) else ""


def _reference(value: object) -> str:
    return value if isinstance(value, str) and 0 < len(value) <= 8192 else ""


def _time(value: object, minimum: int = 0) -> bool:
    return type(value) is int and minimum <= value <= MAX_TIME


def signed_time(value: object) -> bool:
    return _time(value, MIN_TIME)


def _number(value: object) -> bool:
    return type(value) is float and math.isfinite(value)


def _enum(values: dict, value: object):
    return values.get(value) if isinstance(value, str) else None


@dataclass(frozen=True)
class Track:
    title: str = ""
    artist: str = ""
    album: str = ""
    track_id: str = ""
    art_url: str = ""
    duration_us: int | None = None
    url: str = ""

    @classmethod
    def read(cls, value: object) -> Track:
        metadata = value if isinstance(value, dict) else {}
        artists = metadata.get("xesam:artist")
        artist = ", ".join(filter(None, map(_string, artists[:64]))) if isinstance(artists, (tuple, list)) else _string(artists)
        length = metadata.get("mpris:length")
        track_id = _reference(metadata.get("mpris:trackid"))
        return cls(
            title=_string(metadata.get("xesam:title")),
            artist=artist,
            album=_string(metadata.get("xesam:album")),
            track_id=track_id if track_id != NO_TRACK else "",
            art_url=_reference(metadata.get("mpris:artUrl")),
            duration_us=length if _time(length, 1) else None,
            url=_reference(metadata.get("xesam:url")),
        )

    @property
    def identity(self) -> tuple:
        if self.track_id:
            return ("id", self.track_id)
        if self.url:
            return ("url", self.url)
        return ("metadados", self.title, self.artist, self.album)

    @property
    def has_object_path(self) -> bool:
        return self.track_id != "/" and OBJECT_PATH.fullmatch(self.track_id) is not None


def normalize(name: str, value: object) -> object:
    if name == "Metadata":
        return Track.read(value)
    if name == "PlaybackStatus":
        return _enum(STATUSES, value) or Playback.UNAVAILABLE
    if name == "LoopStatus":
        return _enum(LOOPS, value)
    if name == "Volume":
        return max(0.0, value) if _number(value) else None
    if name == "Rate":
        return value if _number(value) and 0 < abs(value) <= 1000 else None
    if name == "Position":
        return value if _time(value) else None
    return value if type(value) is bool else None


@dataclass(frozen=True)
class Capabilities:
    can_control: bool = False
    methods: frozenset[str] = frozenset()
    writable: frozenset[str] = frozenset()

    def allows(self, operation: str) -> bool:
        return operation in self.methods or operation in self.writable


@dataclass(frozen=True)
class MediaState:
    player: str = ""
    playback: Playback = Playback.UNAVAILABLE
    status: str = "Barramento D-Bus da sessão indisponível."
    track: Track = Track()
    volume: float | None = None
    shuffle: bool | None = None
    loop: Loop | None = None
    capabilities: Capabilities = Capabilities()
    rate: float | None = None
    position_base_us: int | None = None
    position_anchor: float = 0.0
    muted: bool | None = None

    @property
    def has_media(self) -> bool:
        track = self.track
        return self.playback is Playback.PLAYING or bool(
            track.track_id or track.title or track.url or track.artist or track.album
            or track.art_url or track.duration_us or self.position_base_us
        )

    def position_at(self, now: float) -> int | None:
        if self.position_base_us is None:
            return None
        value = self.position_base_us
        if self.playback is Playback.PLAYING and self.rate is not None:
            value += round(max(0, now - self.position_anchor) * self.rate * 1_000_000)
        return min(max(0, value), self.track.duration_us or MAX_TIME)


def select_player(players, mode, preferred, priority):
    """Mesmo critério de Wide para MPRIS e GSMTC, sem mudar o alvo dos comandos."""
    def matches(name, selector):
        name, selector = name.removeprefix(PREFIX), selector.removeprefix(PREFIX)
        return bool(selector) and (name == selector or name.startswith(selector + "."))

    def rank(player):
        activity = {Playback.PLAYING: 0, Playback.PAUSED: 1, Playback.STOPPED: 2}[player.snapshot.playback]
        order = next((i for i, item in enumerate(priority) if matches(player.name, item)), len(priority))
        if mode == "follow":
            return activity, -player.playback_changed_at, order, player.name
        return order, activity, -player.playback_changed_at, player.name

    choices = (player for player in players
               if player.loaded and player.snapshot.playback is not Playback.UNAVAILABLE
               and (mode != "preferred" or matches(player.name, preferred)))
    return min(choices, key=rank, default=None)
