"""Projeção visual de Playlists para o compositor comum."""

from dataclasses import replace

from .appearance import Appearance
from .control_visual import ControlFrame, Feedback
from .now_playing import sample_cover
from .render import MusicState, NowPlayingFrame, VisualState
from .spotify_catalog import Content
from .spotify_playlists import AUTH, LABELS

PLAYLIST_DEFAULT = Appearance.read(None, playlist=True)

MISSING = {"unavailable", "restricted", "context_unavailable", "empty", "removed"}
ERRORS = AUTH | {"forbidden", "connection", "rate_limited", "quota_exceeded", "unconfirmed"}
LCD_LABELS = {"unavailable": "Sem dispositivo", "restricted": "Destino restrito", "empty": "Contexto vazio",
              "context_unavailable": "Conteúdo indisponível", "removed": "Faixa indisponível",
              "unsupported": "Modo indisponível", "unknown": "Estado desconhecido", "working": "Aguarde…",
              "unauthorized": "Conecte a conta", "connection": "Falha de conexão", "destination": "Abra Reprodução",
              "partial": "Ajustes incompletos", "context_started": "Primeira faixa incerta",
              "fallback": "Sem posição salva", "fallback_removed": "Faixa salva indisponível"}


def snapshot(status, content, style, options, cover=None, feedback=Feedback()):
    visual = (VisualState.UNAVAILABLE if status in MISSING else
              VisualState.UNSUPPORTED if status == "unsupported" else VisualState.READY)
    # A capa do conteúdo continua visível durante a configuração do destino.
    if cover is not None and status in ("unavailable", "restricted"):
        visual = VisualState.READY
    index = {"inactive": 0, "active": 1, "paused": 2}.get(status)
    if index is None and cover is not None and status != "working":
        index = 0
    symbol_style = ("symbol", "symbol_color", "symbol_size", "symbol_align", "symbol_x", "symbol_y",
                    "symbol_rotation", "symbol_opacity")
    show_symbol = options.show_symbol
    if show_symbol is None:
        show_symbol = any(getattr(style, field) != getattr(PLAYLIST_DEFAULT, field) for field in symbol_style)
        show_symbol |= index is not None and bool(options.looks[index].color)
    frame = ControlFrame(symbol="pause" if status == "active" else "play" if status == "paused" else "playlist",
                         feedback=feedback, like=True, cover_crop=options.cover_crop, cover_darken=options.cover_darken,
                         playlist=True, show_symbol=cover is None or show_symbol)
    lines = []
    if index is not None:
        look = options.looks[index]
        if options.state_text and look.text:
            lines.append(look.text)
        frame = replace(frame, color=look.color, image=look.image, opacity=look.opacity,
                        text_color=look.text_color, text_size=look.text_size,
                        glow=options.indicator_color if status == "active" and options.glow else "",
                        light=((index != 0, options.indicator_color, options.indicator_size,
                                options.indicator_x, options.indicator_y) if options.indicator else None))
    if visual is VisualState.READY and status not in ("unconfigured", "inactive", "active", "paused") and (
            cover is None or options.show_error):
        lines.append(LCD_LABELS.get(status, LABELS.get(status, LABELS["unknown"])))
        if status in ERRORS and (options.show_error or cover is None):
            frame = replace(frame, symbol="like-error", color="#ff9d94", show_symbol=True)
    elif visual is not VisualState.READY:
        frame = replace(frame, state_label=LCD_LABELS.get(status, "Indisponível"))
    if content is not None:
        if options.show_title and content.name:
            lines.append(content.name)
        if options.show_artist:
            if content.track_total is not None:
                lines.append(f"{content.track_total} músicas")
            if content.total is not None and content.total != content.track_total:
                lines.append(f"{content.total} itens")
    music = NowPlayingFrame(MusicState.PLAYING, cover=cover if visual is VisualState.READY else None)
    return visual, music, replace(frame, lines=tuple(lines)), LABELS.get(status, LABELS["unknown"])


def example(style, options, sample):
    kind = sample if sample in ("album", "track") else "playlist"
    title = {"album": "Horizonte de vidro", "track": "Maré de estrelas"}.get(kind, "Luzes da cidade")
    item = Content(f"spotify:{kind}:" + "A" * 22, title, total=18 if kind == "playlist" else None,
                   track_total=12 if kind == "album" else None)
    status = {"off": "inactive", "on": "active", "one": "paused", "error": "connection"}.get(
        sample, sample if sample in LABELS else "active")
    feedback = Feedback(pulse=options.intensity) if sample == "pressed" and options.animate else Feedback()
    cover = sample_cover() if style.background_mode == "cover" else None
    return snapshot(status, item, style, options, cover, feedback)
