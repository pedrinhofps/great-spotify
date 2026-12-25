"""Registro, roteamento e ciclo de vida dos contextos ativos."""

import base64
import binascii
import json
import logging
from math import gcd
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from struct import pack
import time

from gi.repository import Gio, GLib

from .appearance import ACTION_SYMBOLS, Appearance, number
from .artwork import Artwork
from .controls import MODE_PROPERTIES, VOLUME_ACTIONS, PlaybackControls
from .control_visual import (LABELS, VOLUME_KEYS, ControlFrame, ControlVisual, Feedback, control_frame,
                             sample_control, state_index)
from .like_visual import ERRORS as LIKE_ERRORS, LIKE_DEFAULT, example as like_example, snapshot as like_snapshot
from .lcd import MODELS, SquarePlacement, WidePlacement, compatible_grid
from .services import CommandResult, Covers, Media
from .scheduling import Scheduler
from .mpris_state import Loop, MediaState, Playback, PREFIX
from .now_playing import PLAY_DEFAULT, SAMPLE_STATES, music_state, play_frame, sample_cover, sample_frame
from .personal_commands import PersonalCommands
from .personalization import PersonalizationError, asset_refs, compose_theme, merge, resolve
from .playlist_options import PlaylistOptions
from .playlist_visual import (LCD_LABELS as PLAYLIST_LCD_LABELS, PLAYLIST_DEFAULT,
                              example as playlist_example, snapshot as playlist_snapshot)
from . import encoders, protocol
from .protocol import valid_id
from .render import MusicState, NowPlayingFrame, Surface, VisualEngine, VisualState, wide_scroll_distance
from .settings import ACTION_PREFIX, MAX_REVISION, Settings, VolumeOptions, read_settings, volume_method
from .spotify_library import LABELS as LIBRARY_LABELS, READ, TOGGLE, target_for
from .spotify_catalog import COLLABORATIVE, MAX_BROWSE_OFFSET, PRIVATE, SAVED, content_uri, typed_uri
from .spotify_credentials import SCOPES, client_id
from .spotify_models import HttpResult
from .spotify_playlists import LABELS as PLAYLIST_LABELS, PLAY, READ_PLAYER, error_state
from .visual_assets import MAX_UPLOAD, PNG, InvalidImage
from .wide import KIND as WIDE_KIND, MOTION_MS, WideFrame, WideMotion, WideOptions, WideStyle, advances, example, project

LOG = logging.getLogger(__name__)
PLUGIN_DIRECTORY = Path(__file__).resolve().parent.parent
LOOP_LABELS = {Loop.OFF: "Desativada", Loop.ALL: "Tudo", Loop.ONE: "Uma faixa"}
NEXT = ACTION_PREFIX + "next"
REPEAT = ACTION_PREFIX + "repeat"
PLAYPAUSE = ACTION_PREFIX + "playpause"
ENCODER = ACTION_PREFIX + "encoder"
WIDE = ACTION_PREFIX + WIDE_KIND
LIKE = ACTION_PREFIX + "like"
PLAYLIST = ACTION_PREFIX + "playlist"
ART_ACTIONS = (PLAYPAUSE, WIDE, LIKE, PLAYLIST)
PROGRESS_MS = 500
ANIMATION_TICK = .050
CONTROL_DEFAULTS = {kind: ControlVisual.read(None, kind) for kind in ACTION_SYMBOLS if kind != "playpause"}
CONTROL_EXAMPLES = {
    "next": (), "previous": (), "volumeup": ("low", "high"), "volumedown": ("low", "high"),
    "mute": ("off", "on"), "shuffle": ("off", "on"), "repeat": ("off", "on", "one"),
}
VISUAL_ACTIONS = {ACTION_PREFIX + kind: symbol for kind, symbol in ACTION_SYMBOLS.items()}
INSPECTED_ACTIONS = {*VISUAL_ACTIONS, WIDE}
VISUAL_OPERATIONS = {
    "next": ("Next",), "previous": ("Previous", "SetPosition", "Seek"),
    "playpause": ("Play", "Pause"), "volumeup": ("Volume",), "volumedown": ("Volume",),
    "mute": ("Volume",), "shuffle": ("Shuffle",), "repeat": ("LoopStatus",),
}
PREVIEW_STATES = {"ready": VisualState.READY, "unavailable": VisualState.UNAVAILABLE,
                  "unsupported": VisualState.UNSUPPORTED}
LCD_PNG_HEADER = PNG + pack(">I4sII", 13, b"IHDR", *Surface.LCD.value)
WIDE_PNG_HEADER = PNG + pack(">I4sII", 13, b"IHDR", *Surface.WIDE_KEY.value)


def load_manifest() -> dict:
    with (PLUGIN_DIRECTORY / "manifest.json").open(encoding="utf-8") as source:
        return json.load(source)


@dataclass
class ControlEffect:
    animation_end: float
    volume_end: float
    result_end: float = 0
    label: str = ""
    tone: str = ""
    repaint_at: float = 0
    burst_end: float = 0

    def frame(self, now: float, style: ControlVisual) -> Feedback:
        strength = max(0, min(1, (self.animation_end - now) * 1000 / style.animation_ms))
        pulse = min(100, round(style.intensity * strength / 5) * 5) if style.animate else 0
        showing = self.result_end > now
        burst = max(0, min(1, (self.burst_end - now) * 1000 / style.like_animation_ms))
        burst = round(burst * style.like_intensity / 5) * 5 if style.like_animation else 0
        return Feedback(self.label if showing else "", self.tone if showing else "", pulse, self.volume_end > now,
                        burst)

    def next_change(self, now: float) -> float | None:
        deadlines = [deadline for deadline in (self.volume_end, self.result_end) if deadline > now]
        if self.repaint_at:
            deadlines.append(self.repaint_at)
        if self.animation_end > now:
            deadlines.append(min(self.animation_end, now + ANIMATION_TICK))
        if self.burst_end > now:
            deadlines.append(min(self.burst_end, now + ANIMATION_TICK))
        return min(deadlines, default=None)


@dataclass
class ActionContext:
    action: str
    settings: Settings | None
    pressed: bool = False
    encoder: encoders.Encoder | None = None
    last_result: CommandResult | None = None
    placement: SquarePlacement | WidePlacement | None = None
    last_frame: bytes | None = None
    image_ticket: object | None = None
    control_projection: tuple | None = None
    effect: ControlEffect | None = None
    activation: int = 0
    themed: Settings | None = None
    like_target: tuple | None = None
    library_result: str = ""
    playlist_result: str = ""


class HostSession:
    """Usa a mesma máquina de estados com Soup, asyncio e host em memória."""

    def __init__(
        self,
        manifest: dict,
        send: Callable[[dict], bool],
        on_press: Callable[[str, ActionContext], None] | None = None,
        *,
        media: Media | None = None,
        controls: PlaybackControls | None = None,
        volume=None,
        visual: VisualEngine | None = None,
        lcd_enabled: bool = False,
        artwork: Covers | None = None,
        clock: Callable[[], float] = time.monotonic,
        spotify=None,
        library=None,
        playlists=None,
        scheduler: Scheduler | None = None,
        codec=protocol,
        on_dial: Callable[[encoders.Gesture], None] | None = None,
    ) -> None:
        self.scheduler = scheduler if scheduler is not None else GLib
        self.actions = {action["UUID"] for action in manifest["Actions"]}
        self.version = manifest["Version"]
        self.codec = codec
        self.on_dial = on_dial
        self.encoder_actions = {a["UUID"] for a in manifest["Actions"] if "Encoder" in a.get("Controllers", ())}
        self.send = send
        self.on_press = on_press
        self.media = media
        self.spotify = spotify
        self.library = library
        self.library_idle = None
        self.library_generation = spotify.generation if spotify is not None else 0
        self.like_previews = {}
        self.playlists = playlists
        self.playlist_queries = {}
        self.playlist_destinations = {}
        self.playlist_previews = {}
        self.playlist_idle = None
        self.playlist_generation = spotify.generation if spotify is not None else 0
        if playlists is not None:
            playlists.on_change = self._queue_playlist_update
        if library is not None:
            library.on_change = self._queue_library_update
        self.spotify_inspectors: set[str] = set()
        self.spotify_local = False
        if spotify is not None:
            spotify.on_change = self._spotify_changed
        self.controls = controls
        self.volume = volume
        self.cancel_volume = None
        self.visual = visual
        self.artwork = artwork if artwork is not None else Artwork()
        self.artwork.on_change = self._artwork_changed
        self.progress_source: object | None = None
        self.effect_source: object | None = None
        self.progress_interval = PROGRESS_MS
        self.wide_previews: dict[str, tuple[WideOptions, WideStyle, MediaState, WideFrame]] = {}
        self.cancel_wide_updates = None
        self.wide_idle = None
        self.wide_deadlines: dict[tuple[str, bool], float] = {}
        self.wide_motion: dict[tuple[str, bool], WideMotion] = {}
        self.motion_deadlines: dict[tuple[str, bool], float] = {}
        self.play_tick_due = 0.0
        self.clock = clock
        self.play_previews: dict[str, tuple[Appearance, NowPlayingFrame | None]] = {}
        self.lcd_enabled = lcd_enabled
        # O valor indica se a identidade anunciada permite também LCD quadrado.
        self.lcd_devices: dict[str, bool] = {}
        self.visual_inspectors: dict[str, str] = {}
        self.control_previews: dict[str, tuple[ControlVisual, int | None, str,
                                                tuple[VisualState, ControlFrame | None, str]]] = {}
        self.cancel_visual_updates: Callable[[], None] | None = None
        self.connected = False
        self.contexts: dict[str, ActionContext] = {}
        self.personal = PersonalCommands(visual.assets, self._personal_preview) if visual is not None else None
        self._theme_idle = None
        self._theme_dirty: set[str] = set()

    def open(self, uuid: str) -> bool:
        if self.connected or not valid_id(uuid):
            return False
        self.connected = self.send(self.codec.register_message(uuid))
        if self.connected and self.controls is not None:
            self.controls.open()
        if self.connected and (self.visual is not None or self.library is not None) and self.media is not None:
            self.cancel_visual_updates = self.media.subscribe(self._media_changed)
            if self.volume is not None:
                self.cancel_volume = self.volume.subscribe_volume(self._volume_changed)
        return self.connected

    def disconnect(self) -> None:
        self.connected = False
        self.contexts.clear()
        self.lcd_devices.clear()
        self.visual_inspectors.clear()
        self.spotify_inspectors.clear()
        self.like_previews.clear()
        self.playlist_previews.clear()
        for key in tuple(self.playlist_queries):
            self.playlist_queries.pop(key).cancel()
        self.playlist_destinations.clear()
        if self.playlists is not None:
            self.playlists.targets.clear()
            self.playlists.reset()
        if self.playlist_idle is not None:
            self.scheduler.source_remove(self.playlist_idle)
            self.playlist_idle = None
        if self.library_idle is not None:
            self.scheduler.source_remove(self.library_idle)
            self.library_idle = None
        if self.library is not None:
            self.library.set_targets(())
        if self.personal is not None:
            self.personal.candidates.clear()
        if self._theme_idle is not None:
            self.scheduler.source_remove(self._theme_idle)
            self._theme_idle = None
        self._theme_dirty.clear()
        self.control_previews.clear()
        self.play_previews.clear()
        self.wide_previews.clear()
        self.wide_deadlines.clear()
        self.wide_motion.clear()
        self.motion_deadlines.clear()
        if self.cancel_wide_updates is not None:
            self.cancel_wide_updates()
            self.cancel_wide_updates = None
        if self.wide_idle is not None:
            self.scheduler.source_remove(self.wide_idle)
            self.wide_idle = None
        self.artwork.request()
        self._stop_progress()
        self._schedule_effects()
        if self.cancel_volume is not None:
            self.cancel_volume()
            self.cancel_volume = None
        if self.cancel_visual_updates is not None:
            self.cancel_visual_updates()
            self.cancel_visual_updates = None
        if self.controls is not None:
            self.controls.close()

    def receive(self, data: bytes) -> None:
        if not self.connected:
            return
        packet = self.codec.decode(data)
        if packet is None:
            return

        self._handle(packet)

    def _handle(self, packet):
        if packet.event in self.codec.DEVICE_EVENTS:
            if packet.event == "deviceDidDisconnect":
                for key, binding in tuple(self.contexts.items()):
                    if binding.encoder and binding.encoder.device == packet.device:
                        self.contexts.pop(key)
                        self._forget_dial(key)
            self._update_device(packet)
            return

        context = self.contexts.get(packet.context)
        if packet.event == "propertyInspectorDidAppear" and packet.action in (INSPECTED_ACTIONS | {ENCODER}) and self.visual is not None:
            # O inspector pode abrir no intervalo entre a atribuição e willAppear.
            self.visual_inspectors[packet.context] = packet.action
            return
        if packet.event == "propertyInspectorDidDisappear":
            self.visual_inspectors.pop(packet.context, None)
            self.spotify_inspectors.discard(packet.context)
            if self.personal is not None:
                self.personal.candidates.pop(packet.context, None)
            self.control_previews.pop(packet.context, None)
            play_preview = self.play_previews.pop(packet.context, None)
            wide_preview = self.wide_previews.pop(packet.context, None)
            like_preview = self.like_previews.pop(packet.context, None)
            playlist_preview = self.playlist_previews.pop(packet.context, None)
            self._cancel_playlist_query(packet.context)
            self.playlist_destinations.pop(packet.context, None)
            if any(x is not None for x in (play_preview, wide_preview, like_preview, playlist_preview)):
                self._sync_playback()
            return
        if (packet.event == "sendToPlugin" and packet.payload.get("command") == "spotify-connection"):
            if self.spotify is not None and self.visual_inspectors.get(packet.context) == packet.action:
                self._spotify_command(packet.context, packet.payload)
            return
        if packet.event == "sendToPlugin" and packet.payload.get("command") == "spotify-playlists":
            dial_query = (context and context.encoder and packet.action == context.action
                          and packet.payload.get("operation") in ("mine", "resolve", "cancel"))
            if (self.playlists is not None and (packet.action == PLAYLIST or dial_query)
                    and self.visual_inspectors.get(packet.context) == packet.action):
                self._playlist_command(packet.context, packet.payload)
            return
        if (context is None and packet.event == "sendToPlugin" and packet.action in INSPECTED_ACTIONS
                and self.visual_inspectors.get(packet.context) == packet.action):
            self._visual_request(packet.context, packet.action, packet.payload)
            return
        if packet.event == "willAppear":
            if context is not None and context.placement is not None and (
                    packet.action != context.action or self._placement(packet) != context.placement):
                # O mesmo identificador não pode descrever duas superfícies.
                context.placement = context.last_frame = context.image_ticket = context.effect = None
                self._sync_playback()
                self._schedule_effects()
            if packet.action == ENCODER and packet.payload.get("controller") != "Encoder":
                return
            if context is None and packet.action in self.actions:
                encoder = None
                if packet.payload.get("controller") == "Encoder":
                    column = encoders.position(packet.payload)
                    if (column is None or not packet.device or packet.action not in self.encoder_actions
                            or packet.action == WIDE or packet.payload.get("isInMultiAction") is True):
                        return
                    encoder = encoders.Encoder(packet.device, column)
                binding = ActionContext(
                    packet.action, read_settings(packet.payload.get("settings", {}), packet.action),
                    placement=None if encoder else self._placement(packet), encoder=encoder,
                )
                self.contexts[packet.context] = binding
                if encoder:
                    self._configure_dial(packet.context, binding, packet.payload.get("settings", {}))
                    return
                self._resolve_theme(binding, packet.payload.get("settings", {}))
                if binding.action in ART_ACTIONS:
                    self._sync_playback()
                self._update_image(packet.context, binding)
            return

        if context is None or packet.action not in (None, context.action):
            return

        if packet.event in encoders.EVENTS:
            if context.encoder and packet.action == context.action and self.on_dial:
                gesture = context.encoder.accept(packet)
                if gesture:
                    self.on_dial(gesture)
            return
        if (packet.event in ("keyDown", "keyUp")
                and (context.encoder or packet.payload.get("controller") == "Encoder")):
            return
        if context.encoder and packet.device not in (None, context.encoder.device):
            return
        if packet.event == "willDisappear":
            self.contexts.pop(packet.context)
            if context.encoder:
                self._forget_dial(packet.context)
                return
            if context.action == PLAYLIST and self.playlists is not None:
                self.playlists.forget(packet.context)
            if context.action in ART_ACTIONS:
                self._sync_playback()
            if context.effect is not None:
                self._schedule_effects()
        elif packet.event == "didReceiveSettings" and context.encoder:
            updated = read_settings(packet.payload["settings"], context.action)
            if updated and (not context.settings or updated.revision >= context.settings.revision):
                context.settings = updated
                self._configure_dial(packet.context, context, packet.payload["settings"])
        elif packet.event == "didReceiveSettings":
            self._apply_settings(packet.context, context, packet.payload["settings"])
        elif packet.event == "keyDown" and not context.pressed:
            context.pressed = True
            # A atribuição já pode carregar uma revisão cujo aviso ainda não chegou.
            raw = packet.payload.get("settings")
            if (context.action in (REPEAT, PLAYLIST) or self._volume_action(context.action)) and isinstance(raw, dict):
                self._apply_settings(packet.context, context, raw, from_press=True)
            if context.settings and context.settings.debug_logging:
                LOG.info("Depuração. Pressão recebida no contexto ativo.")
            if self.on_press is not None:
                self.on_press(packet.context, context)
            if context.action == PLAYLIST:
                self._start_playlist(packet.context, context)
                return
            if context.action == LIKE:
                self._toggle_like(packet.context, context)
                return
            context.activation += 1
            activation = context.activation
            self._press_effect(packet.context, context)
            if self.controls is not None and context.action != WIDE:
                settings = context.settings
                self.controls.submit(
                    context.action, settings,
                    lambda result: self._control_result(packet.context, context, result, activation, settings),
                    current=lambda: self.contexts.get(packet.context) is context and (
                        not self._volume_action(context.action) or context.settings == settings),
                )
            if context.effect is not None:
                self._update_image(packet.context, context)
        elif packet.event == "keyUp":
            context.pressed = False
        elif packet.event == "sendToPlugin":
            command = packet.payload.get("command")
            if command == "diagnostico":
                self._diagnose(packet.context, context)
            elif context.action in INSPECTED_ACTIONS and self.visual is not None and context.settings is not None:
                if context.settings.visual_compatible:
                    self._visual_request(packet.context, context.action, packet.payload)

    def _configure_dial(self, context_id, binding, raw):
        """O adaptador Windows interpreta o mapa de movimentos."""

    def _forget_dial(self, context_id):
        """O adaptador pode manter rotas enquanto o contexto existir."""

    def _apply_settings(self, context_id, binding, raw, *, from_press=False):
        previous = binding.settings
        if previous is None:
            return
        incoming = read_settings(raw, binding.action)
        if from_press and (incoming is None or incoming.revision <= previous.revision):
            return
        if incoming is not None and incoming.revision < previous.revision:
            return
        if binding.action == REPEAT:
            if incoming == previous:
                return
            if incoming is None or incoming.options != previous.options:
                binding.activation += 1
                binding.last_result = None
        if binding.action == PLAYLIST and (incoming is None or incoming.options != previous.options):
            binding.playlist_result = ""
        binding.settings = incoming
        if binding.action == WIDE:
            self.wide_deadlines.pop((context_id, False), None)
        self._resolve_theme(binding, raw)
        if binding.action in ART_ACTIONS:
            self._sync_playback()
        if binding.action not in (PLAYPAUSE, WIDE) and binding.effect is not None:
            binding.effect = None
            self._schedule_effects()
        self._update_image(context_id, binding)

    def _emit(self, message: dict) -> bool:
        if self.send(message):
            return True
        self.disconnect()
        return False

    def _spotify_changed(self):
        if self.playlists is not None:
            if self.playlist_generation != self.spotify.generation:
                self.playlist_generation = self.spotify.generation
                for key in tuple(self.playlist_queries):
                    self.playlist_queries.pop(key).cancel()
                for _, binding in self._playlist_bindings():
                    binding.playlist_result = ""
                    binding.effect = None
            self.playlists.sync_session()
            self._queue_playlist_update()
        if self.library is not None:
            self._queue_library_update()
        else:
            self._spotify_status()

    def _spotify_command(self, context_id, payload):
        operation = payload.get("operation")
        action = self.visual_inspectors.get(context_id)
        playlist_scopes = {"playlists-read": PRIVATE, "playlists-collaborative": PRIVATE | COLLABORATIVE,
                           "playlists-saved": SAVED, "playlists-devices": READ_PLAYER, "playlists-play": PLAY}
        if isinstance(operation, str) and operation in playlist_scopes:
            if action != PLAYLIST or self.playlists is None:
                return
        elif operation in ("library-read", "library-write", "confirm-library", "revoke-library"):
            if self.library is None or (operation not in ("confirm-library", "revoke-library") and
                    (action not in (LIKE, WIDE) or operation == "library-write" and action != LIKE)):
                return
        elif operation not in ("status", "configure", "connect", "cancel", "disconnect"):
            return
        self.spotify_inspectors.add(context_id)
        identifier = payload.get("clientId")
        if (operation != "connect" and self.playlists is not None and isinstance(identifier, str) and
                client_id(identifier) and self.spotify.config.client_id and
                identifier != self.spotify.config.client_id and not self.spotify.busy):
            self.playlists.memory.clear()
        self.spotify.initialize()
        if operation == "status":
            if self.library is not None:
                self.library.request_account()
            self._spotify_status()
        elif operation in ("library-read", "library-write"):
            self.spotify.connect(payload.get("clientId"), TOGGLE if operation == "library-write" else READ)
        elif operation in ("confirm-library", "revoke-library"):
            self.library.confirm(payload.get("accountId"), payload.get("generation"), operation == "confirm-library")
        elif isinstance(operation, str) and operation in playlist_scopes:
            self.spotify.connect(payload.get("clientId"), playlist_scopes[operation])
        elif operation == "configure":
            self.spotify.set_client_id(payload.get("clientId"))
        elif operation == "connect":
            account = self.library.account if self.library is not None else None
            if self.spotify.tokens is None:
                self.spotify.connect(identifier, SCOPES)
            elif identifier == self.spotify.config.client_id and account is not None:
                self.spotify.connect(identifier, SCOPES, account=account["id"])
            else:
                self._spotify_status()
        elif operation == "cancel":
            self.spotify.cancel()
        elif operation == "disconnect":
            if self.playlists is not None:
                self.playlists.memory.clear()
            self.spotify.disconnect()

    def _spotify_status(self):
        if not self.connected or not self.spotify_inspectors:
            return
        self.spotify_local = self.media is not None and self.media.available
        status = {**self.spotify.status(), "mpris": self.spotify_local, "generation": self.spotify.generation}
        if getattr(self, "identity", None) and self.library.account:
            status["computer"] = self.identity.status()
        for context_id in tuple(self.spotify_inspectors):
            connection = status
            if self.library is not None:
                connection = {**status, **self.library.status()}
            if not self._emit(self.codec.context_message("sendToPropertyInspector", context_id, {"spotifyConnection": connection})):
                break
            if self.playlists is not None and self.visual_inspectors.get(context_id) == PLAYLIST:
                self._send_playlist_destination(context_id)

    def _diagnose(self, context_id: str, context: ActionContext) -> None:
        diagnostic = {
            "versao": self.version,
            "configuracao": "carregada" if context.settings else "versao-incompativel",
        }
        if context.action == WIDE and context.settings is not None:
            state = self._wide_state(context.settings.options)
            target = "Wide Key confirmada." if self._lcd_active(context_id, context) else "Destino LCD não confirmado."
            player = state.player or state.status
            diagnostic["estado"] = f"{player[:100]} · {target}"
        if context.action == LIKE:
            state, target = self._like_source()
            status = self.library.state_for(target) if self.library is not None and target else state
            diagnostic["estado"] = LIBRARY_LABELS.get(context.library_result, LIBRARY_LABELS[status])
        if context.action == PLAYLIST and context.settings is not None and self.playlists is not None:
            diagnostic["estado"] = context.playlist_result or PLAYLIST_LABELS[
                self.playlists.status(context_id, context.settings.options)]
        if context.last_result is not None:
            diagnostic["controle"] = context.last_result.value
        name = MODE_PROPERTIES.get(context.action.removeprefix(ACTION_PREFIX))
        if name is not None and self.media is not None:
            diagnostic["estado"] = self._playback_mode_status(name)
        self._emit(self.codec.context_message("sendToPropertyInspector", context_id, {"diagnostico": diagnostic}))

    def _cancel_playlist_query(self, context_id, channel=None):
        for key in tuple(self.playlist_queries):
            if key[0] == context_id and (channel is None or key[1] == channel):
                self.playlist_queries.pop(key).cancel()

    def _send_playlist_destination(self, context_id):
        status = self.playlists.destination(context_id)
        if status != self.playlist_destinations.get(context_id):
            self.playlist_destinations[context_id] = status
            self._emit(self.codec.context_message("sendToPropertyInspector", context_id, {"playlistDestination": status}))

    def _playlist_command(self, context_id, payload):
        operation, request = payload.get("operation"), payload.get("request")
        if type(request) is not int or not 0 <= request <= MAX_REVISION or not isinstance(operation, str):
            return
        if operation == "cancel":
            channel = payload.get("channel")
            if channel in ("mine", "catalog", "selection", "devices", "items"):
                self._cancel_playlist_query(context_id, channel)
            return
        channel = {"mine": "mine", "browse": "catalog", "items": "items",
                   "devices": "devices", "confirm": "devices", "clear-device": "devices"}.get(operation, "selection")
        self._cancel_playlist_query(context_id, channel)
        service = self.playlists
        service.sync_session()
        key = (context_id, channel)
        cancel = self.playlist_queries[key] = Gio.Cancellable()

        def reply(result):
            if self.playlist_queries.get(key) is not cancel or not self.connected:
                return
            if not isinstance(result.data, dict) or result.data.get("more") is not True:
                self.playlist_queries.pop(key)
            if result.error in ("stale", "cancelled"):
                return
            response = {"request": request, "operation": operation}
            if result.error:
                if operation == "mine":
                    response["error"] = {
                        "unauthorized": "Conecte a conta Spotify para carregar suas playlists.",
                        "insufficient_scope": "Atualize a autorização para carregar suas playlists.",
                        "forbidden": "O Spotify restringiu a listagem para esta conta ou aplicativo.",
                        "not_found": "O Spotify não disponibilizou a listagem para este aplicativo.",
                        "invalid_response": "O Spotify retornou uma lista incompleta ou inválida.",
                    }.get(result.error, PLAYLIST_LABELS[error_state(result.error)])
                else:
                    response["error"] = (result.error if result.error.startswith("Informe ") else
                                         PLAYLIST_LABELS[error_state(result.error)])
            else:
                response.update(result.data)
            self._emit(self.codec.context_message("sendToPropertyInspector", context_id, {"playlistResponse": response}))

        uri = content_uri(payload.get("uri"))
        if operation == "mine":
            service.catalog.my_playlists(reply, cancel)
        elif operation == "devices":
            service.offer(context_id, reply, cancel)
        elif operation == "confirm":
            ok = service.confirm(context_id, payload.get("ticket"), payload.get("index"))
            reply(HttpResult(data={"confirmed": True}) if ok else
                  HttpResult(error="Informe um computador ativo da lista atual. Atualize os dispositivos e tente novamente."))
            self._send_playlist_destination(context_id)
        elif operation == "clear-device":
            service.forget(context_id)
            reply(HttpResult(data={"cleared": True}))
            self._send_playlist_destination(context_id)
        elif operation == "browse":
            mode, term, offset = (payload.get(key) for key in ("mode", "term", "offset"))
            if (mode in ("mine", "saved", "playlist", "album", "track") and isinstance(term, str)
                    and len(term) <= 100 and type(offset) is int and 0 <= offset <= MAX_BROWSE_OFFSET):
                if term or mode in ("mine", "saved"):
                    service.catalog.browse(mode, term, offset, reply, cancel, fresh=payload.get("fresh") is True)
                else:
                    reply(HttpResult(data={"results": [], "next": None}))
            else:
                reply(HttpResult(error="invalid_request"))
        elif operation == "resolve":
            if not uri:
                reply(HttpResult(error="Informe um link oficial ou URI de playlist, álbum ou faixa."))
            else:
                def resolved(result):
                    if result.error in ("cancelled", "stale"):
                        reply(result)
                        return
                    reply(HttpResult(data={"selected": result.data.public() if result.data else {"uri": uri},
                                           "notice": PLAYLIST_LABELS[error_state(result.error)] if result.error else ""}))
                service.catalog.details(uri, resolved, cancel, fresh=payload.get("fresh") is True)
        elif operation == "items" and (typed_uri(uri, "playlist") or typed_uri(uri, "album")):
            def received(result):
                if result.error:
                    reply(result)
                    return
                items, total, complete = result.data
                service.count_items(uri, result.data)
                identities = Counter(item.original or item.uri for item in items)
                reply(HttpResult(data={"items": [item.public() for item in items if item.playable
                                                  and identities[item.original or item.uri] == 1],
                                       "complete": complete, "total": total}))
            service.catalog.items(uri, received, cancel)
        else:
            reply(HttpResult(error="invalid_request"))

    def _playlist_bindings(self):
        return ((context_id, binding) for context_id, binding in tuple(self.contexts.items())
                if not binding.encoder and binding.action == PLAYLIST and binding.settings is not None)

    def _sync_playlists(self):
        targets = {("preview", context_id): (options, style.background_mode == "cover")
                   for context_id, (options, style, _, _) in self.playlist_previews.items()}
        counts = {options.uri for options, _, visuals, _ in self.playlist_previews.values() if visuals.show_artist}
        for context_id, binding in self._playlist_bindings():
            style = (binding.themed or binding.settings).appearance or PLAYLIST_DEFAULT
            lcd = self._lcd_active(context_id, binding)
            if lcd or context_id in self.playlists.confirmed or context_id in self.playlists.automatic:
                targets[context_id] = (binding.settings.options, lcd and style.background_mode == "cover")
            if lcd and self._control_style(binding).show_artist:
                counts.add(binding.settings.options.uri)
        self.playlists.set_targets(targets, counts)

    def _playlist_urls(self):
        for options, wants_cover in self.playlists.targets.values():
            content = self.playlists.content(options.uri) if wants_cover else None
            if content and content.cover:
                yield content.cover

    def _playlist_snapshot(self, context_id, options, style, visuals, feedback=Feedback()):
        content = self.playlists.content(options.uri) if self.playlists is not None else None
        cover = self.artwork.current(content.cover) if content and content.cover and style.background_mode == "cover" else None
        status = self.playlists.status(context_id, options) if self.playlists is not None else "unsupported"
        return playlist_snapshot(status, content, style, visuals, cover, feedback)

    def _queue_playlist_update(self):
        if self.connected and self.playlist_idle is None:
            self.playlist_idle = self.scheduler.idle_add(self._playlist_changed)

    def _playlist_changed(self):
        self.playlist_idle = None
        if not self.connected:
            return False
        self._sync_playback()
        for context_id, binding in self._playlist_bindings():
            self._update_image(context_id, binding)
        for context, (options, style, visuals, previous) in tuple(self.playlist_previews.items()):
            projected = self._playlist_snapshot(context, options, style, visuals)
            if projected != previous:
                self.playlist_previews[context] = options, style, visuals, projected
                content = self.playlists.content(options.uri)
                self._emit(self.codec.context_message("sendToPropertyInspector", context, {"visualStateChanged": True,
                           "playlistContent": content.public() if content else None}))
        for context in tuple(self.spotify_inspectors):
            if self.visual_inspectors.get(context) == PLAYLIST:
                self._send_playlist_destination(context)
        return False

    def _start_playlist(self, context_id, binding, *, route=None, valid=None):
        if self.playlists is None or binding.settings is None:
            return
        options = (route or binding.settings).options

        def current():
            if valid is not None:
                return valid()
            return (self.contexts.get(context_id) is binding and binding.settings is not None
                    and binding.settings.options == options)

        def done(result, details=()):
            if not current():
                return
            label = PLAYLIST_LABELS[result] + (" " + ", ".join(details) + "." if details else "")
            binding.playlist_result = label
            self._emit(self.codec.context_message("sendToPropertyInspector", context_id, {"playlistExecution": label}))
            if self._can_show_effect(context_id, binding):
                style = self._control_style(binding)
                if result != "started" and style.feedback_ms:
                    now = self.clock()
                    effect = binding.effect or ControlEffect(0, 0)
                    effect.label = PLAYLIST_LCD_LABELS.get(result, PLAYLIST_LABELS[result])
                    effect.tone = "error"
                    effect.result_end = now + style.feedback_ms / 1000
                    binding.effect = effect
                    self._schedule_effects()
                self._update_image(context_id, binding)

        self._press_effect(context_id, binding)
        if binding.effect:
            self._update_image(context_id, binding)
        self.playlists.start(context_id, options, current, done)

    def _playback_mode_status(self, name: str) -> str:
        if not self.media.available:
            return CommandResult.UNAVAILABLE.value
        state = self.media.state
        if name == "Shuffle" and state.shuffle is not None:
            status = "Aleatório ativo." if state.shuffle else "Aleatório inativo."
        elif name == "LoopStatus" and state.loop is not None:
            status = f"Repetição atual — {LOOP_LABELS[state.loop]}."
        elif self.media.write_is_declared(name):
            return CommandResult.UNKNOWN_STATE.value
        else:
            return CommandResult.UNSUPPORTED.value
        if not state.capabilities.allows(name):
            status += " O controle está indisponível."
        return status

    def _control_result(self, context_id: str, binding: ActionContext, result: CommandResult,
                        activation: int, settings: Settings | None) -> None:
        if self.contexts.get(context_id) is not binding:
            return
        if (binding.action == REPEAT and binding.settings is not None and settings is not None
                and binding.settings.options != settings.options):
            return
        if result is not binding.last_result and result not in (
                CommandResult.CONFIRMED, CommandResult.ACCEPTED, CommandResult.AT_LIMIT):
            LOG.warning("%s", result.value)
        binding.last_result = result
        if activation != binding.activation:
            return
        if (not self._can_show_effect(context_id, binding) or self._visual_state(binding.action, volume_method(binding.settings)) is not VisualState.READY
                or result in (CommandResult.STALE, CommandResult.CANCELLED)):
            return
        style = self._control_style(binding)
        now = self.clock()
        effect = binding.effect or ControlEffect(0, 0)
        if result not in (CommandResult.CONFIRMED, CommandResult.ACCEPTED, CommandResult.AT_LIMIT):
            unavailable = result in (CommandResult.UNAVAILABLE, CommandResult.UNSUPPORTED)
            effect.label = "Controle indisponível" if unavailable else "Falha no comando"
            effect.tone = "neutral" if unavailable else "error"
            effect.result_end = now + style.feedback_ms / 1000
        if style.volume_mode == "pressed" and result in (CommandResult.CONFIRMED, CommandResult.AT_LIMIT):
            effect.volume_end = now + style.volume_ms / 1000
        if effect.next_change(now) is not None:
            effect.repaint_at = effect.repaint_at or now + ANIMATION_TICK
            binding.effect = effect
            self._schedule_effects()

    def _can_show_effect(self, context_id: str, binding: ActionContext) -> bool:
        return (self.visual is not None and binding.action in VISUAL_ACTIONS and binding.action != PLAYPAUSE
                and binding.settings is not None and binding.settings.visual_compatible
                and self._lcd_active(context_id, binding))

    def _control_style(self, binding: ActionContext) -> ControlVisual:
        return (binding.themed or binding.settings).control_visual or CONTROL_DEFAULTS[binding.action.removeprefix(ACTION_PREFIX)]

    def _press_effect(self, context_id: str, binding: ActionContext) -> None:
        if not self._can_show_effect(context_id, binding) or self._visual_state(binding.action, volume_method(binding.settings)) is not VisualState.READY:
            return
        style = self._control_style(binding)
        now = self.clock()
        animation_end = now + style.animation_ms / 1000 if style.animate else 0
        volume_end = now + style.volume_ms / 1000 if style.volume_mode == "pressed" else 0
        if animation_end or volume_end or binding.effect is not None:
            binding.effect = ControlEffect(animation_end, volume_end)
            self._schedule_effects()

    def _schedule_effects(self) -> None:
        if self.effect_source is not None:
            self.scheduler.source_remove(self.effect_source)
            self.effect_source = None
        now = self.clock()
        deadlines = [binding.effect.next_change(now) or now for binding in self.contexts.values()
                     if binding.effect is not None]
        if self.connected and deadlines:
            delay = max(1, round((min(deadlines) - now) * 1000))
            self.effect_source = self.scheduler.timeout_add(delay, self._effect_tick)

    def _effect_tick(self) -> bool:
        self.effect_source = None
        now = self.clock()
        for context_id, binding in tuple(self.contexts.items()):
            if binding.effect is None:
                continue
            binding.effect.repaint_at = 0
            if binding.effect.next_change(now) is None:
                binding.effect = None
            self._update_image(context_id, binding)
        self._schedule_effects()
        return False

    def _placement(self, packet):
        if not self.lcd_enabled:
            return None
        if packet.action == WIDE:
            return WidePlacement.read(packet)
        if packet.action in VISUAL_ACTIONS:
            return SquarePlacement.read(packet)
        return None

    def _square_device(self, packet):
        return packet.payload.get("name") in MODELS

    def _update_device(self, packet):
        previous = self.lcd_devices.get(packet.device)
        current = None
        if self.lcd_enabled and packet.event == "deviceDidConnect" and compatible_grid(packet.payload):
            current = self._square_device(packet)
        if previous == current:
            return
        if current is None:
            self.lcd_devices.pop(packet.device, None)
        else:
            self.lcd_devices[packet.device] = current

        # O host pode manter a página visível ao perder o dock e anunciá-lo de
        # novo sem repetir willAppear. A posição só vive enquanto o contexto vive.
        affected = []
        for context_id, binding in self.contexts.items():
            if binding.placement is None or binding.placement.device != packet.device:
                continue
            binding.last_frame = binding.image_ticket = None
            binding.effect = None
            binding.pressed = False
            if self._lcd_active(context_id, binding):
                if self.personal is not None:
                    binding.themed = resolve(binding.settings, binding.action.removeprefix(ACTION_PREFIX),
                                             self.personal.store.data["theme"])
                affected.append((context_id, binding))
        self._sync_playback()
        self._schedule_effects()
        for context_id, binding in affected:
            self._update_image(context_id, binding)

    def _lcd_active(self, context_id: str, binding: ActionContext) -> bool:
        if (not self.lcd_enabled or not self.connected or self.contexts.get(context_id) is not binding
                or binding.action not in INSPECTED_ACTIONS or binding.placement is None):
            return False
        device = self.lcd_devices.get(binding.placement.device)
        # Apenas a Wide Key tem geometria própria no protocolo. Os destinos
        # sem LCD usam o tamanho de fallback, jamais 452 × 196 em (3, 2).
        return device is True or (device is not None and isinstance(binding.placement, WidePlacement))

    def image_guard(self, context_id):
        """Revalidar o destino antes de retirar um PNG da fila assíncrona."""
        binding = self.contexts.get(context_id)
        ticket = binding.image_ticket if binding else None
        return lambda: (ticket is not None and binding.image_ticket is ticket
                        and self._lcd_active(context_id, binding))

    def present_lcd(self, context_id: str, binding: ActionContext, frame: bytes) -> bool:
        """Publicar somente se a sessão confirmou o destino e a instância segue ativa."""
        if not self._lcd_active(context_id, binding):
            return False
        if not frame.startswith(WIDE_PNG_HEADER if binding.action == WIDE else LCD_PNG_HEADER):
            return False
        if binding.last_frame == frame:
            return True
        binding.last_frame = frame
        binding.image_ticket = object()
        return self._emit(self.codec.image_message(context_id, frame))

    def _volume_action(self, action):
        return self.volume is not None and action.removeprefix(ACTION_PREFIX) in VOLUME_ACTIONS

    def _volume_provider(self, method):
        return self.volume.provider(method) if hasattr(self.volume, "provider") else self.volume

    def _visual_state(self, action: str, method="internal") -> VisualState:
        if self._volume_action(action):
            return VisualState.READY if self._volume_provider(method).available else VisualState.UNAVAILABLE
        if action == PLAYLIST:
            return VisualState.READY
        if self.media is None or not self.media.available:
            return VisualState.UNAVAILABLE
        if action == LIKE:
            state, target = self._like_source()
            if target:
                return VisualState.READY
            return VisualState.UNAVAILABLE if state == "unavailable" else VisualState.UNSUPPORTED
        operations = VISUAL_OPERATIONS[action.removeprefix(ACTION_PREFIX)]
        if not any(self.media.state.capabilities.allows(operation) for operation in operations):
            return VisualState.UNSUPPORTED
        return VisualState.READY

    def _update_image(self, context_id: str, binding: ActionContext, *, refresh_position=True, observed=False) -> None:
        if (self.visual is None or binding.settings is None or not binding.settings.visual_compatible
                or not self._lcd_active(context_id, binding)):
            return
        if binding.action == WIDE:
            style = (binding.themed or binding.settings).wide_style
            state = self._wide_state(binding.settings.options)
            projected, _ = self._wide_frame((context_id, False), state, style, binding.settings.options,
                                            refresh_position=refresh_position)
            frame = self.visual.wide_frame(style, projected)
        elif binding.action == LIKE:
            style = (binding.themed or binding.settings).appearance or LIKE_DEFAULT
            options = self._control_style(binding)
            feedback = binding.effect.frame(self.clock(), options) if binding.effect is not None else Feedback()
            status, music, control, _ = self._like_snapshot(style, options, feedback)
            frame = self.visual.frame(Surface.LCD, "like", style, status, music, control)
        elif binding.action == PLAYLIST:
            style = (binding.themed or binding.settings).appearance or PLAYLIST_DEFAULT
            options = self._control_style(binding)
            feedback = binding.effect.frame(self.clock(), options) if binding.effect else Feedback()
            status, music, control, _ = self._playlist_snapshot(context_id, binding.settings.options, style, options, feedback)
            frame = self.visual.frame(Surface.LCD, "playlist", style, status, music, control)
        elif binding.action == PLAYPAUSE:
            style = (binding.themed or binding.settings).appearance or PLAY_DEFAULT
            frame = self.visual.frame(Surface.LCD, "play", style, music=self._music_frame(style))
        else:
            style = (binding.themed or binding.settings).appearance or Appearance()
            options = self._control_style(binding)
            step = binding.settings.options.step if isinstance(binding.settings.options, VolumeOptions) else None
            feedback = binding.effect.frame(self.clock(), options) if binding.effect is not None else Feedback()
            status, control, _ = self._control_snapshot(binding.action, options, step, feedback,
                                                        volume_method(binding.settings))
            # Não consultar o compositor por mudanças de mídia que não
            # alteram o controle. Ajustes e reconexão sempre repintam.
            projection = style, status, control
            if observed and binding.last_frame is not None and binding.control_projection == projection:
                return
            binding.control_projection = projection
            frame = self.visual.frame(Surface.LCD, VISUAL_ACTIONS[binding.action], style, status, control=control)
        self.present_lcd(context_id, binding, frame)

    def _control_snapshot(self, action: str, options: ControlVisual, step: int | None,
                          feedback: Feedback = Feedback(), method="internal") -> tuple[VisualState, ControlFrame | None, str]:
        status = self._visual_state(action, method)
        if status is not VisualState.READY:
            return status, None, status.value
        kind = action.removeprefix(ACTION_PREFIX)
        state = self._volume_provider(method).state if self._volume_action(action) else self.media.state
        index = state_index(kind, state)
        label = LABELS[kind][index] if index is not None else ""
        return status, control_frame(kind, state, options, step, feedback), label

    def _media_changed(self, _state: object) -> None:
        if self.spotify_inspectors and self.spotify_local != self.media.available:
            self._spotify_status()
        self._sync_playback()
        schedule = False
        _, target = self._like_source()
        for context_id, binding in tuple(self.contexts.items()):
            if self._volume_action(binding.action):
                continue
            if binding.action == LIKE and binding.like_target != target:
                binding.like_target, binding.effect, binding.library_result = target, None, ""
                binding.activation += 1
                schedule = True
            if binding.effect is not None and binding.action != LIKE:
                schedule = True
                if self._visual_state(binding.action, volume_method(binding.settings)) is VisualState.READY:
                    # A confirmação e PropertiesChanged normalmente chegam na mesma janela.
                    binding.effect.repaint_at = binding.effect.repaint_at or self.clock() + ANIMATION_TICK
                    continue
                binding.effect = None
            if binding.action != WIDE:
                self._update_image(context_id, binding, observed=True)
        if schedule:
            self._schedule_effects()
        self._notify_play_previews()
        self._notify_like_previews()
        self._control_previews(False)

    def _volume_changed(self):
        for context_id, binding in tuple(self.contexts.items()):
            if self._volume_action(binding.action) and not binding.encoder:
                self._update_image(context_id, binding, observed=True)
        self._control_previews(True)

    def _control_previews(self, mixer):
        for context_id, (options, step, method, previous) in tuple(self.control_previews.items()):
            action = self.visual_inspectors.get(context_id)
            if action is None or self._volume_action(action) != mixer:
                continue
            current = self._control_snapshot(action, options, step, method=method)
            if current != previous:
                self.control_previews[context_id] = options, step, method, current
                if not self._emit(self.codec.context_message("sendToPropertyInspector", context_id, {"visualStateChanged": True})):
                    break

    def _library_target(self, state):
        return target_for(self.media, state)

    def _like_source(self):
        state = self.media.state if self.media is not None else MediaState()
        return self._library_target(state)

    def _like_snapshot(self, style, options, feedback=Feedback()):
        state = self.media.state if self.media is not None else MediaState()
        status, target = self._like_source()
        if target is not None:
            status = self.library.state_for(target) if self.library is not None else "unauthorized"
        cover = self.artwork.current(state.track.art_url) if style.background_mode == "cover" else None
        return like_snapshot(state, style, options, status, cover, feedback)

    def _toggle_like(self, context, binding, *, valid=None):
        if binding.settings is None or self.library is None:
            return
        status, target = self._like_source()
        binding.like_target = target
        if target is not None and self.library.busy(target):
            return
        binding.activation += 1
        activation = binding.activation
        session_generation = self.spotify.generation

        def current():
            return (self.contexts.get(context) is binding and binding.activation == activation
                    and (valid is None or valid()) and self._like_source()[1] == target
                    and self.spotify.generation == session_generation)

        def done(result):
            if not current() or result == "cancelled":
                return
            binding.library_result = result
            if not binding.encoder and context in self.spotify_inspectors:
                self._diagnose(context, binding)
            if not self._can_show_effect(context, binding):
                return
            style = self._control_style(binding)
            effect = binding.effect or ControlEffect(0, 0)
            now = self.clock()
            if result in LIKE_ERRORS and style.show_error:
                effect.label = LIBRARY_LABELS[result]
                effect.tone = "error"
                effect.result_end = now + style.feedback_ms / 1000
            effect.burst_end = now + style.like_animation_ms / 1000 if result == "on" and style.like_animation else 0
            binding.effect = effect
            self._update_image(context, binding)
            self._schedule_effects()

        self._press_effect(context, binding)
        if target is None:
            done(status)
        else:
            self.spotify.initialize()
            self.library.toggle(target, current, done)
        self._update_image(context, binding)

    def _dial_likes(self):
        return False

    def _like_bindings(self):
        for context, binding in tuple(self.contexts.items()):
            if binding.action == LIKE and self._can_show_effect(context, binding):
                yield context, binding

    def _queue_library_update(self):
        if self.connected and self.library_idle is None:
            self.library_idle = self.scheduler.idle_add(self._library_changed)

    def _library_changed(self):
        self.library_idle = None
        if not self.connected:
            return False
        if self.library_generation != self.spotify.generation:
            self.library_generation = self.spotify.generation
            for _, binding in self._like_bindings():
                binding.effect = None
                binding.library_result = ""
            self._schedule_effects()
        if self.spotify_inspectors or any(self._like_bindings()):
            self.library.request_account()
        self._sync_playback()
        self._spotify_status()
        for context, binding in (*self._like_bindings(), *self._wide_bindings()):
            self._update_image(context, binding, refresh_position=False)
        self._notify_like_previews()
        self._notify_wide_previews(refresh_position=False)
        return False

    def _notify_like_previews(self):
        for context, (style, options, previous) in tuple(self.like_previews.items()):
            projected = self._like_snapshot(style, options)
            if projected != previous:
                self.like_previews[context] = style, options, projected
                if not self._emit(self.codec.context_message("sendToPropertyInspector", context, {"visualStateChanged": True})):
                    break

    def _music_frame(self, style: Appearance) -> NowPlayingFrame:
        media = self.media
        state = media.state if media is not None else MediaState()
        status = music_state(state, media is not None and media.available)
        position = media.position_us() if media is not None and style.play.show_progress else None
        return play_frame(state, status, style, position, self.artwork.current())

    def _play_bindings(self):
        for context_id, binding in tuple(self.contexts.items()):
            if (binding.action == PLAYPAUSE and binding.settings is not None and binding.settings.visual_compatible
                    and self._lcd_active(context_id, binding)):
                yield context_id, binding

    def _progress_enabled(self) -> bool:
        media = self.media
        if media is None or not media.available or music_state(media.state, True) is not MusicState.PLAYING:
            return False
        duration, position = media.state.track.duration_us, media.position_us()
        rate = media.state.rate
        if not duration or position is None or not rate or (position <= 0 if rate < 0 else position >= duration):
            return False
        return (any(((binding.themed or binding.settings).appearance or PLAY_DEFAULT).play.show_progress
                    for _, binding in self._play_bindings())
                or any(style.play.show_progress for style, _ in self.play_previews.values()))

    def _wide_state(self, options: WideOptions) -> MediaState:
        if self.media is None:
            return MediaState()
        return self.media.display_state(options.mode, options.preferred, options.priority)

    def _wide_frame(self, key, state, style, options, *, refresh_position=True):
        cover = self.artwork.current(state.track.art_url) if style.wants_cover else None
        now = self.clock()
        motion = self.wide_motion.setdefault(key, WideMotion())
        motion.update(state, style, options.animation_ms, now)
        if refresh_position or motion.position_time is None:
            motion.position_time = now
        liked = None
        if self.library is not None and "showLike" in style.flags:
            _, target = self._library_target(state)
            if target:
                liked = self.library.state_for(target)
        frame = project(state, style, motion.position_time, cover, liked=liked)
        return motion.apply(frame, wide_scroll_distance(style, frame), now)

    def _wide_bindings(self):
        for context_id, binding in tuple(self.contexts.items()):
            if (binding.action == WIDE and binding.settings is not None and binding.settings.visual_compatible
                    and self._lcd_active(context_id, binding)):
                yield context_id, binding

    def _wide_sources(self):
        for context_id, binding in self._wide_bindings():
            yield (context_id, False), binding.settings.options, (binding.themed or binding.settings).wide_style
        for context_id, (options, style, _, _) in tuple(self.wide_previews.items()):
            yield (context_id, True), options, style

    def _queue_wide_update(self):
        if self.wide_idle is None:
            self.wide_idle = self.scheduler.idle_add(self._wide_changed)

    def _wide_changed(self):
        self.wide_idle = None
        self._sync_playback()
        for context_id, binding in self._wide_bindings():
            self._update_image(context_id, binding)
        self._notify_wide_previews()
        return False

    def _sync_playback(self) -> None:
        if self.visual is None or not self.connected:
            return
        cover_needed = any(((binding.themed or binding.settings).appearance or PLAY_DEFAULT).background_mode == "cover"
                           for _, binding in self._play_bindings())
        cover_needed = cover_needed or any(style.background_mode == "cover" for style, _ in self.play_previews.values())
        cover_needed = cover_needed or any(
            ((binding.themed or binding.settings).appearance or LIKE_DEFAULT).background_mode == "cover"
            for _, binding in self._like_bindings()
        ) or any(style.background_mode == "cover" for style, _, _ in self.like_previews.values())
        media = self.media
        has_art = cover_needed and media is not None and media.available and media.state.has_media
        primary = media.state.track.art_url if has_art else ""
        wide = list(self._wide_sources())
        if wide and media is not None:
            if self.cancel_wide_updates is None:
                self.cancel_wide_updates = media.observe_players(self._queue_wide_update)
        elif self.cancel_wide_updates is not None:
            self.cancel_wide_updates()
            self.cancel_wide_updates = None
        if self.library is not None:
            _, target = self._like_source()
            targets = {target} if self.like_previews or self._dial_likes() or any(self._like_bindings()) else set()
            targets.update(self._library_target(self._wide_state(options))[1]
                           for _, options, style in wide if "showLike" in style.flags)
            self.library.set_targets(targets)
        urls = []
        intervals = [PROGRESS_MS] if self._progress_enabled() else []
        now = self.clock()
        deadlines = {}
        motion_deadlines = {}
        active = {key for key, _, _ in wide}
        self.wide_motion = {key: motion for key, motion in self.wide_motion.items() if key in active}
        for key, options, style in wide:
            state = self._wide_state(options)
            if style.wants_cover and state.has_media and state.playback in (Playback.PLAYING, Playback.PAUSED):
                if state.track.art_url and state.track.art_url not in urls:
                    urls.append(state.track.art_url)
            if advances(state, style, now):
                intervals.append(options.interval_ms)
                deadlines[key] = self.wide_deadlines.get(key, now + options.interval_ms / 1000)
            _, moving = self._wide_frame(key, state, style, options)
            if moving:
                intervals.append(MOTION_MS)
                motion_deadlines[key] = self.motion_deadlines.get(key, now + MOTION_MS / 1000)
        self.wide_deadlines = deadlines
        self.motion_deadlines = motion_deadlines
        if self.playlists is not None:
            self._sync_playlists()
            urls.extend(self._playlist_urls())
        if urls:
            self.artwork.request(primary, tuple(urls))
        else:
            self.artwork.request(primary)
        interval = gcd(*intervals)
        if not interval or interval != self.progress_interval:
            self._stop_progress()
        if interval and self.progress_source is None:
            self.progress_interval = interval
            self.progress_source = self.scheduler.timeout_add(interval, self._progress_tick)

    def _stop_progress(self) -> None:
        if self.progress_source is not None:
            self.scheduler.source_remove(self.progress_source)
            self.progress_source = None

    def _progress_tick(self) -> bool:
        now = self.clock()
        old_source = self.progress_source
        play = self._progress_enabled()
        if play and (now >= self.play_tick_due - .005 or not (self.wide_deadlines or self.motion_deadlines)):
            self.play_tick_due = now + PROGRESS_MS / 1000
            for context_id, binding in self._play_bindings():
                self._update_image(context_id, binding)
            self._notify_play_previews()
        expired = False
        for key, options, style in tuple(self._wide_sources()):
            deadline = self.wide_deadlines.get(key, float("inf"))
            motion_due = self.motion_deadlines.get(key, float("inf"))
            if min(deadline, motion_due) > now + .005:
                continue
            context_id, preview = key
            refresh_position = deadline <= now + .005
            if preview:
                self._notify_wide_previews(context_id, refresh_position=refresh_position)
            elif (binding := self.contexts.get(context_id)) is not None:
                self._update_image(context_id, binding, refresh_position=refresh_position)
            if refresh_position:
                if advances(self._wide_state(options), style, now):
                    self.wide_deadlines[key] = max(now, deadline) + options.interval_ms / 1000
                else:
                    self.wide_deadlines.pop(key, None)
                    expired = True
            if motion_due <= now + .005:
                motion = self.wide_motion[key]
                if motion.moving:
                    self.motion_deadlines[key] = max(now, motion_due) + MOTION_MS / 1000
                else:
                    self.motion_deadlines.pop(key, None)
                    expired = True
        if expired:
            self._sync_playback()
        enabled = (play or bool(self.wide_deadlines or self.motion_deadlines)) and self.connected
        if not enabled:
            self.progress_source = None
        return enabled and self.progress_source == old_source

    def _artwork_changed(self) -> None:
        for context_id, binding in (*self._play_bindings(), *self._wide_bindings(), *self._like_bindings()):
            self._update_image(context_id, binding)
        self._notify_play_previews()
        self._notify_wide_previews()
        self._notify_like_previews()
        if self.playlists is not None:
            self._queue_playlist_update()

    def _notify_wide_previews(self, only=None, *, refresh_position=True):
        for context_id, (options, style, previous, projected) in tuple(self.wide_previews.items()):
            if only is not None and context_id != only:
                continue
            state = self._wide_state(options)
            frame, _ = self._wide_frame((context_id, True), state, style, options,
                                        refresh_position=refresh_position)
            if (state.player, frame) != (previous.player, projected):
                self.wide_previews[context_id] = options, style, state, frame
                if not self._emit(self.codec.context_message("sendToPropertyInspector", context_id, {"visualStateChanged": True})):
                    break

    def _wide_preview_frame(self, context_id, style, payload):
        options = WideOptions.read(payload.get("wide") if isinstance(payload.get("wide"), dict) else {})
        name = payload.get("state")
        if name == "actual" or name is None:
            state = self._wide_state(options)
            key = (context_id, True)
            if self.visual_inspectors.get(context_id) == WIDE:
                previous = self.wide_previews.get(context_id)
                changed = previous is None or previous[:2] != (options, style)
                frame, _ = self._wide_frame(key, state, style, options, refresh_position=changed)
                self.wide_previews[context_id] = options, style, state, frame
                if changed:
                    self._sync_playback()
            else:
                cover = self.artwork.current(state.track.art_url) if style.wants_cover else None
                frame = project(state, style, self.clock(), cover)
            label = state.player.removeprefix(PREFIX) or state.status
        else:
            if self.wide_previews.pop(context_id, None) is not None:
                self._sync_playback()
            frame = project(example(name), style, self.clock(), sample_cover(),
                            liked={"liked": "on", "unliked": "off"}.get(name))
            label = "Exemplo offline"
        return self.visual.wide_frame(style, frame), label, frame.cover

    def _notify_play_previews(self) -> None:
        for context_id, (style, previous) in tuple(self.play_previews.items()):
            current = self._music_frame(style)
            if current != previous:
                self.play_previews[context_id] = (style, current)
                if not self._emit(self.codec.context_message("sendToPropertyInspector", context_id, {"visualStateChanged": True})):
                    break

    def _play_preview(self, context_id: str, style: Appearance, preview_state: object) -> NowPlayingFrame:
        sample = SAMPLE_STATES.get(preview_state) if isinstance(preview_state, str) else None
        observed = preview_state == "actual" and self.visual_inspectors.get(context_id) == PLAYPAUSE
        if observed:
            self.play_previews[context_id] = (style, None)
        else:
            self.play_previews.pop(context_id, None)
        self._sync_playback()
        frame = self._music_frame(style) if sample is None else sample_frame(style, sample)
        if observed:
            self.play_previews[context_id] = (style, frame)
        return frame

    def _visual_request(self, context_id: str, action: str, payload: dict) -> None:
        command, request = payload.get("command"), payload.get("request")
        if type(request) is not int or not 0 <= request <= MAX_REVISION:
            return
        if command == "personal":
            if self.visual_inspectors.get(context_id) == action:
                self._personal_command(context_id, action, payload, request)
            return
        if command == "legacy-appearance":
            if self.visual_inspectors.get(context_id) != action:
                return
            raw = payload.get("settings")
            if not isinstance(raw, dict):
                return
            settings = read_settings(raw, action)
            if settings is None or not settings.visual_compatible or not settings.follow_theme:
                return
            visual = raw.get("visual")
            resolved = resolve(settings, action.removeprefix(ACTION_PREFIX), self.personal.store.data["theme"])
            if resolved is not settings:
                visual = merge(visual or {}, resolved.to_host()["visual"])
            self._emit(self.codec.context_message("sendToPropertyInspector", context_id,
                                       {"legacyAppearance": {"request": request, "visual": visual}}))
            return
        if command == "visual-preview":
            kind = action.removeprefix(ACTION_PREFIX)
            raw = payload.get("visual")
            link = payload.get("themeLink")
            theme = self.personal.store.data["theme"]
            if isinstance(link, dict) and link.get("follow") is True and theme["enabled"]:
                overrides = link.get("overrides")
                raw = compose_theme(kind, raw, theme["visual"], theme["replaceCover"],
                                    overrides[:64] if isinstance(overrides, list) else ())
            style = WideStyle.read(raw) if action == WIDE else Appearance.read(
                raw, playpause=action == PLAYPAUSE, like=action == LIKE, playlist=action == PLAYLIST)
            if style is None:
                return
            preview_state = payload.get("state")
            cover = None
            if action == WIDE:
                frame, label, cover = self._wide_preview_frame(context_id, style, payload)
            elif action == LIKE:
                options = ControlVisual.read(raw, kind)
                observed = preview_state in (None, "actual") and self.visual_inspectors.get(context_id) == LIKE
                if observed:
                    self.like_previews[context_id] = (style, options, None)
                else:
                    self.like_previews.pop(context_id, None)
                self._sync_playback()
                if observed:
                    snapshot = self._like_snapshot(style, options)
                    self.like_previews[context_id] = style, options, snapshot
                else:
                    snapshot = like_example(style, options, preview_state if isinstance(preview_state, str) else "off")
                state, music, control, label = snapshot
                cover = music.cover
                frame = self.visual.frame(Surface.LCD, "like", style, state, music, control)
            elif action == PLAYLIST:
                visual_options = ControlVisual.read(raw, kind)
                options = PlaylistOptions.read(payload)
                if preview_state in (None, "actual") and self.visual_inspectors.get(context_id) == action:
                    self.playlist_previews[context_id] = (options, style, visual_options, None)
                    self._sync_playback()
                    snapshot = self._playlist_snapshot(context_id, options, style, visual_options)
                    self.playlist_previews[context_id] = (options, style, visual_options, snapshot)
                else:
                    self.playlist_previews.pop(context_id, None)
                    self._sync_playback()
                    snapshot = playlist_example(style, visual_options, preview_state if isinstance(preview_state, str) else "inactive")
                state, music, control, label = snapshot
                cover = music.cover
                frame = self.visual.frame(Surface.LCD, "playlist", style, state, music, control)
            elif action == PLAYPAUSE:
                music = self._play_preview(context_id, style, preview_state)
                cover = music.cover
                label = music.state.value
                frame = self.visual.frame(Surface.LCD, "play", style, music=music)
            else:
                kind = action.removeprefix(ACTION_PREFIX)
                option = ControlVisual.read(raw, kind)
                step = None
                if kind in VOLUME_KEYS:
                    current = self.contexts.get(context_id)
                    saved = current.settings.options if current is not None and current.settings else None
                    step = number(payload.get("volumeStep"), 1, 100, saved.step if isinstance(saved, VolumeOptions) else 10)
                state = PREVIEW_STATES.get(preview_state) if isinstance(preview_state, str) else None
                self.control_previews.pop(context_id, None)
                if preview_state == "actual" or preview_state is None:
                    method = payload.get("volumeMethod")
                    if method not in ("internal", "mixer"):
                        method = volume_method(getattr(self.contexts.get(context_id), "settings", None))
                    state, control, label = self._control_snapshot(action, option, step, method=method)
                    if preview_state == "actual" and self.visual_inspectors.get(context_id) == action:
                        self.control_previews[context_id] = option, step, method, (state, control, label)
                else:
                    examples = (*CONTROL_EXAMPLES[kind], "pressed", "temporary-volume", "error")
                    control = sample_control(kind, preview_state, option, step) if preview_state in examples else None
                    state = state or VisualState.READY
                    label = state.value
                frame = self.visual.frame(Surface.LCD, VISUAL_ACTIONS[action], style, state, control=control)
            binding = self.contexts.get(context_id)
            lcd = binding is not None and self._lcd_active(context_id, binding)
            result = {"visualPreview": {"request": request, "state": label, "lcd": lcd,
                                         "intactArtwork": cover is not None and cover.intact, "image": self.codec.png_uri(frame)}}
        elif command == "visual-import":
            response = {"request": request}
            encoded = payload.get("data")
            try:
                if not isinstance(encoded, str) or len(encoded) > 4 * ((MAX_UPLOAD + 2) // 3):
                    raise InvalidImage("O arquivo excede o limite de 768 KiB do inspector.")
                data = base64.b64decode(encoded, validate=True)
                if len(data) > MAX_UPLOAD:
                    raise InvalidImage("O arquivo excede o limite de 768 KiB do inspector.")
                asset, png = self.visual.assets.canonical(data)
                with self.personal.store.locked(), self.visual.assets.install({asset: png}):
                    self.visual.assets.mark_issued((asset,))
                self.visual.invalidate_assets()
                response["asset"] = asset
            except InvalidImage as error:
                response["error"] = str(error)
            except (binascii.Error, ValueError, OSError):
                response["error"] = "Não foi possível ler ou armazenar a imagem."
            result = {"visualImport": response}
        else:
            return
        self._emit(self.codec.context_message("sendToPropertyInspector", context_id, result))

    def _resolve_theme(self, binding, raw):
        if self.personal is None or binding.action not in INSPECTED_ACTIONS:
            return
        kind = binding.action.removeprefix(ACTION_PREFIX)
        binding.themed = resolve(binding.settings, kind, self.personal.store.data["theme"])
        try:
            self.personal.remember(raw.get("visual"))
        except (OSError, InvalidImage):
            LOG.warning("Não foi possível registrar a referência do botão à biblioteca.")

    def _personal_preview(self, kind, raw, images, volume_step):
        if kind == WIDE_KIND:
            style = WideStyle.read(raw)
            if style is None:
                raise PersonalizationError("Versão da aparência incompatível.")
            frame = project(example("playing"), style, self.clock(), sample_cover())
            return self.visual.wide_frame(style, frame, images)
        style = Appearance.read(raw, playpause=kind == "playpause", like=kind == "like", playlist=kind == "playlist")
        if style is None:
            raise PersonalizationError("Versão da aparência incompatível.")
        music = sample_frame(style, MusicState.PLAYING) if kind == "playpause" else None
        control = (sample_control(kind, "on", ControlVisual.read(raw, kind),
                                  number(volume_step, 1, 100, 10) if kind in VOLUME_KEYS else None)
                   if music is None else None)
        state = VisualState.READY
        if kind == "like":
            state, music, control, _ = like_example(style, ControlVisual.read(raw, kind), "on")
        if kind == "playlist":
            state, music, control, _ = playlist_example(style, ControlVisual.read(raw, kind), "active")
        if images:
            return self.visual.preview_with_assets(Surface.LCD, ACTION_SYMBOLS[kind], style,
                                                   state, music, control, images)
        return self.visual.frame(Surface.LCD, ACTION_SYMBOLS[kind], style, state, music, control)

    def _personal_command(self, context, action, payload, request):
        service = self.personal
        previous = service.store.data["theme"]
        revision = service.store.data["revision"]
        active = {asset for binding in self.contexts.values() if binding.settings is not None
                  for asset in asset_refs(binding.settings.to_host().get("visual"))}
        kind = action.removeprefix(ACTION_PREFIX)
        try:
            response = service.run(context, kind, payload, active)
            if response.pop("assetsChanged", False):
                self.visual.invalidate_assets()
        except (PersonalizationError, InvalidImage) as error:
            response = {"error": str(error)}
        except (OSError, ValueError, RecursionError):
            response = {"error": "Não foi possível validar ou armazenar a personalização."}
        if not self._emit(self.codec.context_message("sendToPropertyInspector", context,
                                          {"personalResult": {"request": request, **response}})):
            return
        theme = service.store.data["theme"]
        if theme != previous:
            for context_id, binding in self.contexts.items():
                if binding.action not in INSPECTED_ACTIONS or not self._lcd_active(context_id, binding):
                    continue
                effective = resolve(binding.settings, binding.action.removeprefix(ACTION_PREFIX), theme)
                if effective != binding.themed:
                    binding.themed = effective
                    self._theme_dirty.add(context_id)
            if self._theme_dirty and self._theme_idle is None:
                self._theme_idle = self.scheduler.idle_add(self._repaint_theme)
        if (service.store.data["revision"] != revision or response.get("copied")
                or response.get("selected") or response.get("applied")):
            for inspector in tuple(self.visual_inspectors):
                if not self._emit(self.codec.context_message("sendToPropertyInspector", inspector,
                                                  {"personalChanged": True, "themeChanged": theme != previous})):
                    break

    def _repaint_theme(self):
        self._theme_idle = None
        dirty, self._theme_dirty = self._theme_dirty, set()
        self._sync_playback()
        for context in dirty:
            binding = self.contexts.get(context)
            if binding is not None:
                self._update_image(context, binding)
        return False
