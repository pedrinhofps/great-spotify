"""Normalização de snapshots GSMTC. Sem COM, arte remota ou identidade de conta."""
from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import timedelta
import math
import re

from .mpris_state import Capabilities, Loop, MediaState, Playback, Track

SPOTIFY_IDS = {"spotify", "spotify.exe", "spotifyab.spotifymusic_zpdnekdrzrea0!spotify"}
REPEAT = {0: Loop.OFF, 1: Loop.ONE, 2: Loop.ALL}
STATUS = {3: Playback.STOPPED, 4: Playback.PLAYING, 5: Playback.PAUSED}
EMPTY = MediaState(status="Spotify indisponível.")
MICROSECOND = timedelta(microseconds=1)


def application(source: str) -> str:
    # Nunca promover um identificador parcial, caminho ou nome de auxiliar.
    key = source.casefold()
    if key in SPOTIFY_IDS:
        return "spotify"
    for alias, names in {
        "firefox": ("firefox", "mozilla.firefox", "308046b0af4a39cb"),
        "chrome": ("chrome", "googlechrome"),
        "edge": ("msedge", "edge", "microsoft.microsoftedge_8wekyb3d8bbwe!microsoftedge"),
        "vlc": ("vlc", "videolan.vlc"),
    }.items():
        if key.removesuffix(".exe") in names:
            return alias
    # Namespace separado até para "spotify.instance". O texto é só um seletor.
    return "app." + (re.sub("[^a-z0-9_-]+", "-", key).strip("-")[:80] or "unknown")


def playback(info, prior):
    status = STATUS.get(info.PlaybackStatus, Playback.UNAVAILABLE)
    controls = info.Controls
    methods, writable = set(), set()
    shuffle = info.IsShuffleActive
    loop = REPEAT.get(info.AutoRepeatMode)
    rate = info.PlaybackRate
    if rate is None:
        rate = 1.0
    elif not math.isfinite(rate) or abs(rate) > 1000:
        rate = None
    if controls and status is not Playback.UNAVAILABLE:
        for name in ("Next", "Previous", "Play", "Pause"):
            if getattr(controls, f"Is{name}Enabled"):
                methods.add(name)
        if controls.IsPlayPauseToggleEnabled:
            methods.update(("Play", "Pause", "Toggle"))
        if controls.IsPlaybackPositionEnabled:
            methods.update(("Seek", "SetPosition"))
        if controls.IsShuffleEnabled and type(shuffle) is bool:
            writable.add("Shuffle")
        if controls.IsRepeatEnabled and loop is not None:
            writable.add("LoopStatus")
    return replace(prior, playback=status, rate=rate, shuffle=shuffle, loop=loop,
                   capabilities=Capabilities(bool(methods or writable), frozenset(methods), frozenset(writable)),
                   status="" if status is not Playback.UNAVAILABLE else "Reprodução indisponível.")


@dataclass(frozen=True)
class Timeline:
    start: int
    duration: int | None
    position: int
    stamp: float
    minimum: int
    maximum: int

    @classmethod
    def read(cls, timeline):
        start = timeline.StartTime // MICROSECOND
        duration = timeline.EndTime // MICROSECOND - start
        stamp = timeline.LastUpdatedTime
        return cls(start, duration if duration > 0 else None, timeline.Position // MICROSECOND - start,
                   stamp.timestamp() if stamp.year >= 1970 else 0,
                   timeline.MinSeekTime // MICROSECOND, timeline.MaxSeekTime // MICROSECOND)

    def ticks(self, position):
        absolute = self.start + position
        if position < 0 or (self.duration and position > self.duration):
            return None
        if self.minimum >= self.maximum or not self.minimum <= absolute <= self.maximum:
            return None
        return absolute * 10 if -(2**63) <= absolute * 10 < 2**63 else None


def anchor(before, state, previous, sample, now, wall):
    """Só converter a idade de uma amostra nova. Pausa/taxa congelam a âncora anterior."""
    if previous and sample and sample.stamp < previous.stamp:
        sample = previous
    if sample == previous:
        if (before.playback, before.rate) == (state.playback, state.rate):
            return state, previous
        value = before.position_at(now)
    elif sample:
        value = sample.position
        age = wall - sample.stamp
        if state.playback is Playback.PLAYING and state.rate and 0 < age <= 30:
            value += round(age * state.rate * 1_000_000)
        value = max(0, min(value, sample.duration)) if sample.duration else max(0, value)
        state = replace(state, track=replace(state.track, duration_us=sample.duration))
    else:
        state = replace(state, track=replace(state.track, duration_us=None))
        value = None
    return replace(state, position_anchor=now, position_base_us=value), sample


def metadata(props):
    if not props:
        return Track(), None

    def field(name):
        try:
            return getattr(props, name, None)
        except OSError:
            # A referência da miniatura pode expirar antes dos textos.
            return None

    def text(name):
        value = field(name)
        return value.strip()[:8192] if isinstance(value, str) else ""

    return Track(text("Title"), text("Artist"), text("AlbumTitle")), field("Thumbnail")
