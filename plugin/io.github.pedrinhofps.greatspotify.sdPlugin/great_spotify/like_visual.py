"""Composição de Curtir música sem acesso à API ou ao player."""

from dataclasses import replace

from .appearance import Appearance, plain_text
from .control_visual import ControlFrame, Feedback
from .mpris_state import MediaState, Playback, Track
from .now_playing import sample_cover
from .render import MusicState, NowPlayingFrame, VisualState
from .spotify_library import LABELS

LIKE_DEFAULT = Appearance()
ERRORS = frozenset({"unauthorized", "denied", "expired", "revoked", "insufficient_scope", "forbidden",
                    "connection", "rate_limited", "quota_exceeded", "account", "unconfirmed"})
SYMBOLS = {
    "circle": ("like-add", "like-saved"), "plain": ("like-plus", "like-check"),
    "heart": ("like-outline", "like"),
}


def snapshot(state, appearance, options, status, cover=None, feedback=Feedback(), *, offline=False):
    if state.playback not in (Playback.PLAYING, Playback.PAUSED):
        cover = None
    title = plain_text(state.track.title, 256) if options.show_title else ""
    artist = plain_text(state.track.artist, 256) if options.show_artist else ""
    music = NowPlayingFrame(MusicState.EMPTY if status == "no_music" else MusicState.PLAYING,
                            title, artist, cover=cover)
    known = status in ("on", "off")
    index = int(status == "on")
    mode = options.like_symbol
    if mode == "heart" and not offline:
        mode = "circle"
    symbol = SYMBOLS[mode][index]
    visual_state = {"unavailable": VisualState.UNAVAILABLE,
                    "unsupported": VisualState.UNSUPPORTED}.get(status, VisualState.READY)
    lines = [line for line in (title, artist) if line]
    frame = ControlFrame(symbol=symbol, feedback=feedback, like=True, cover_darken=options.cover_darken,
                         cover_crop=options.cover_crop)
    if known:
        look = options.looks[index]
        if options.state_text and look.text:
            lines.insert(0, look.text)
        frame = replace(frame, color=look.color, image=look.image, opacity=look.opacity,
                        text_color=look.text_color, text_size=look.text_size,
                        glow=(look.color or appearance.symbol_color) if index and options.glow else "",
                        official_mark=symbol if not offline and (look.image.asset or appearance.symbol.asset) else "")
    elif visual_state is VisualState.READY:
        lines.insert(0, LABELS[status])
        if status in ERRORS and options.show_error:
            frame = replace(frame, symbol="like-error", color="#ff9d94")
    return (visual_state, music, replace(frame, lines=tuple(lines)), LABELS[status])


def example(appearance, options, sample):
    state = MediaState(playback=Playback.PLAYING,
                       track=Track(title="Maré de estrelas", artist="Luz do Norte"))
    if sample in ("unavailable", "no_music"):
        state = MediaState()
    feedback = {
        "pressed": Feedback(pulse=options.intensity if options.animate else 0),
        "added": Feedback(burst=options.like_intensity if options.like_animation else 0),
    }.get(sample, Feedback())
    status = sample if sample in LABELS else "on" if sample == "added" else "off"
    cover = sample_cover() if appearance.background_mode == "cover" else None
    return snapshot(state, appearance, options, status, cover, feedback, offline=True)
