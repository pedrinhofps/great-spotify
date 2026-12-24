"""Projeção do estado MPRIS confirmado para a ação Play/Pause."""

from functools import lru_cache

from .appearance import Appearance, plain_text
from .services import ArtworkImage
from .mpris_state import MediaState, Playback, Track
from .render import MusicState, NowPlayingFrame, PROGRESS_STEPS
from .visual_assets import svg_surface

PLAY_DEFAULT = Appearance.read(None, playpause=True)
SAMPLE_STATES = {
    "playing": MusicState.PLAYING, "paused": MusicState.PAUSED, "stopped": MusicState.STOPPED,
    "empty": MusicState.EMPTY, "unavailable": MusicState.UNAVAILABLE,
}


def music_state(state: MediaState, available: bool) -> MusicState:
    if not available or state.playback is Playback.UNAVAILABLE:
        return MusicState.UNAVAILABLE
    if state.playback is Playback.PLAYING:
        return MusicState.PLAYING
    if not state.has_media:
        return MusicState.EMPTY
    return MusicState.PAUSED if state.playback is Playback.PAUSED else MusicState.STOPPED


def play_frame(state: MediaState, status: MusicState, style: Appearance,
               position: int | None = None, cover: ArtworkImage | None = None) -> NowPlayingFrame:
    if status in (MusicState.EMPTY, MusicState.UNAVAILABLE):
        return NowPlayingFrame(status)
    options = style.play
    track = state.track
    duration = track.duration_us
    progress = None
    if options.show_progress and duration and position is not None and status is not MusicState.STOPPED:
        progress = round(PROGRESS_STEPS * max(0, min(position, duration)) / duration)
    title = plain_text(track.title, 256) if options.show_title else ""
    artist = plain_text(track.artist, 256) if options.show_artist else ""
    return NowPlayingFrame(status, title, artist, progress, cover if style.background_mode == "cover" else None)


@lru_cache(maxsize=1)
def sample_cover() -> ArtworkImage:
    # Arte própria da prévia. Sem mídia ou identidade visual de serviço externo.
    svg = b"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 260 196">
      <defs><linearGradient id="sky" x2="0" y2="1">
        <stop offset="0" stop-color="#122342"/><stop offset=".63" stop-color="#405166"/>
        <stop offset="1" stop-color="#c47770"/>
      </linearGradient><linearGradient id="sun" x2="1" y2="1">
        <stop offset="0" stop-color="#f6d89e"/><stop offset="1" stop-color="#d88767"/>
      </linearGradient></defs>
      <rect width="260" height="196" fill="url(#sky)"/><circle cx="177" cy="77" r="38" fill="url(#sun)"/>
      <path d="M0 116q60-15 103 3t157-13v90H0z" fill="#244257"/>
      <path d="M0 150q51-36 95-18t165-13v77H0z" fill="#152f45"/>
      <path d="M0 172q71 9 134-24t126-4v52H0z" fill="#101f36"/>
      <g fill="none" stroke="#cf998a" stroke-width="1.1" opacity=".64">
        <path d="M153 122h46m-57 6h52m-19 6h34m-79 15h53m-64 6h43m-13 7h51"/>
      </g>
      <g fill="#f4e2ba"><circle cx="53" cy="31" r="1"/><circle cx="95" cy="54" r="1"/>
      <circle cx="211" cy="20" r="1"/><circle cx="22" cy="69" r="1"/></g>
    </svg>"""
    return ArtworkImage(svg_surface(svg, 260, 196))


def sample_frame(style: Appearance, status: MusicState) -> NowPlayingFrame:
    state = MediaState(track=Track(title="Maré de estrelas", artist="Luz do Norte", duration_us=228_000_000))
    return play_frame(state, status, style, 91_000_000,
                      sample_cover() if style.background_mode == "cover" else None)
