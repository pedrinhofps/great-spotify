"""Composição Windows para o transporte assíncrono. Sem abrir hosts ou contas."""

from uuid import UUID

from .controls import PlaybackControls
from .windows_artwork import WindowsArtwork
from .encoders import EVENTS, GESTURES, Routes, experimental_manifest
from .runtime import ENCODER, LIKE, PLAYLIST, WIDE, HostSession
from .scheduling import AsyncScheduler
from .settings import ACTION_PREFIX, read_settings, VolumeOptions
from .windows_identity import WRITE_WINDOW


OPTION_KEYS = {"previousMode", "restartThresholdSeconds", "volumeStep", "volumeLimit",
               "restoreMode", "restoreVolume", "repeatMode", "repeatOrder", "playlistUri"}


class MediaSession(HostSession):
    def __init__(self, manifest, *args, identity=None, **kwargs):
        self.identity = identity
        declared = experimental_manifest(manifest)
        self.routes = Routes(declared, self._dispatch)
        self.options = {}
        self.volume_reports = {}
        self.last_rotation_like = None
        self.waiting_like = None
        super().__init__(declared, *args, **kwargs, on_dial=self._dial)
        if identity:
            identity.listeners.add(self._identity_changed)

    def _square_device(self, packet):
        # No catálogo Windows 2026.1223.2019 a grade 5x3 tipo 0 só
        # existe no D200(X). O UUID é do cadastro, não do modelo.
        # SquarePlacement ainda exclui origem, Encoder e linha física.
        try:
            device = UUID(packet.device)
        except ValueError:
            return super()._square_device(packet)
        return device.int != 0 and str(device) == packet.device

    def _identity_changed(self):
        if not self.connected:
            return
        self._queue_library_update()
        self._queue_playlist_update()
        if not self.waiting_like:
            return
        revision, deadline, resume = self.waiting_like
        if revision == self.identity.revision and self.identity.resolving:
            return
        self.waiting_like = None
        if revision != self.identity.revision or not self.identity():
            return
        if self.clock() < deadline:
            resume()
        else:
            self.identity.like_issue = "Curtir · Identificação demorada. O comando expirou sem envio."

    def _toggle_like(self, context, binding, *, valid=None):
        link = self.identity
        if not link:
            return super()._toggle_like(context, binding, valid=valid)

        def current():
            # O Windows pode já ter anunciado a próxima faixa enquanto a
            # leitura assíncrona ainda deixa a anterior na tela.
            return not self.media.metadata_pending and (valid is None or valid())

        if not binding.settings or not self.library.confirmed or not link.request_like_target():
            return super()._toggle_like(context, binding, valid=current)
        # Só aguardar a descoberta desta fonte. Nunca transferir a pressão para
        # outra geração, confirmação do usuário ou atribuição do host.
        if self.waiting_like and self.clock() < self.waiting_like[1]:
            return
        settings = binding.settings

        def resume():
            if (self.contexts.get(context) is not binding or binding.settings is not settings
                    or not self.library.confirmed or (valid is not None and not valid())):
                return
            super(MediaSession, self)._toggle_like(context, binding, valid=current)

        self.waiting_like = link.revision, self.clock() + WRITE_WINDOW, resume

    def _sync_playback(self):
        super()._sync_playback()
        self._sync_identity()

    def _library_target(self, state):
        if not self.identity:
            return super()._library_target(state)
        if target := self.identity.target(state):
            return "loading", target
        if self.identity.resolving and state is self.media.state:
            return "loading", None
        return ("unavailable" if not self.media.available else "unsupported"), None

    def _sync_identity(self):
        if self.identity and self.connected:
            wanted = (self.spotify_inspectors or self._dial_likes()
                      or any(PLAYLIST in routes.values() for routes in self.routes.bindings.values())
                      # A origem (0,0) não aceita imagens, mas pode emitir comandos.
                      or self.like_previews or any(b.action == LIKE and b.settings and not b.encoder
                                                   for b in self.contexts.values())
                      or any(b.settings.options.uri for _, b in self._playlist_bindings())
                      or any("showLike" in style.flags and self._wide_state(options) is self.media.state
                             for _, options, style in self._wide_sources())
                      or any(o.uri for o, _ in self.playlists.targets.values()))
            self.identity.sync(bool(wanted))

    def _spotify_command(self, context_id, payload):
        if payload.get("operation") == "revoke-library" and context_id in self.spotify_inspectors:
            self.waiting_like = None
        if self.identity and payload.get("operation") == "confirm-computer":
            if context_id in self.spotify_inspectors:
                self.identity.confirm(payload.get("ticket"), payload.get("generation"))
                self._spotify_status()
            return
        super()._spotify_command(context_id, payload)

    def _handle(self, packet):
        if (packet.event == "sendToPlugin" and packet.payload.get("command") == "local-volume-status"
                and packet.context in self.visual_inspectors):
            self.volume_reports.pop(packet.context, None)
            self._report_volume()
            return
        super()._handle(packet)
        if self.connected and packet.event not in EVENTS:
            self.controls.cancel_obsolete_media()
            if hasattr(self.volume, "sync"):
                self.volume.sync(any(self._volume_action(b.action) and not b.encoder for b in self.contexts.values())
                                 or any(self._volume_action(a) for actions in self.routes.bindings.values()
                                        for a in actions.values())
                                 or any(self._volume_action(a) for a in self.visual_inspectors.values()))
                self._report_volume()
            self._sync_identity()
            # O WebView pode pedir status antes de o host anunciar o inspector.
            if (packet.event == "propertyInspectorDidAppear" and self.spotify
                    and self.visual_inspectors.get(packet.context) == packet.action
                    and (packet.action in (LIKE, PLAYLIST, WIDE)
                         or any(action in (LIKE, PLAYLIST)
                                for action in self.routes.bindings.get(packet.context, {}).values()))):
                self._spotify_command(packet.context, {"operation": "status"})

    def _volume_changed(self):
        super()._volume_changed()
        self._report_volume()

    def _report_volume(self):
        if not self.connected or not hasattr(self.volume, "message"):
            return
        for context in self.volume_reports.keys() - self.visual_inspectors.keys():
            del self.volume_reports[context]
        for context, action in tuple(self.visual_inspectors.items()):
            if (self._volume_action(action) or action == ENCODER or context in self.routes.bindings):
                message = self.volume.message
                if self.volume_reports.get(context) != message:
                    self.volume_reports[context] = message
                    if not self._emit(self.codec.context_message(
                            "sendToPropertyInspector", context, {"localVolume": message})):
                        return

    def _dial_likes(self):
        return any(LIKE in actions.values() for actions in self.routes.bindings.values())

    def _configure_dial(self, context, binding, raw):
        # Uma atualização é atômica. Nunca completar um mapa parcial com comandos novos.
        spec = raw.get("encoder")
        if "encoder" not in raw:
            if binding.action == ENCODER:
                spec = dict(version=1, left=dict(action="volumedown"), right=dict(action="volumeup"),
                            press=dict(action="playpause"), release=dict(action="none"))
            else:
                kind = binding.action.removeprefix(ACTION_PREFIX)
                key = {"volumeup": "right", "volumedown": "left", "mute": "press"}.get(kind)
                spec = {"version": 1, **{d: {"action": "none"} for d in GESTURES}}
                if key:
                    spec[key] = dict(raw if raw.get("schemaVersion") == 2 else {}, action=kind)
        actions, settings = {}, {}
        if (binding.settings and isinstance(spec, dict) and type(spec.get("version")) is int
                and spec["version"] == 1 and GESTURES <= spec.keys()):
            for key in GESTURES:
                choice = spec[key]
                if not isinstance(choice, dict) or not isinstance(choice.get("action"), str):
                    continue
                action = ACTION_PREFIX + choice["action"]
                if action not in self.routes.allowed:
                    continue
                if action == LIKE and key in ("left", "right") and choice.get("allowRotation") is not True:
                    continue
                # Só opções funcionais. A revisão pertence ao contexto, não ao movimento.
                data = {k: v for k, v in choice.items() if k in OPTION_KEYS}
                cfg = read_settings(dict(data, schemaVersion=2), action) or read_settings({}, action)
                actions[key] = action
                settings[key] = cfg
        old = self.routes.bindings.get(context, {})
        for key in GESTURES:
            index = context, key
            if (key in ("press", "release") and (actions.get(key) != old.get(key)
                    or settings.get(key) != self.options.get(index))):
                binding.encoder.pressed = False
            if key not in actions:
                self.options.pop(index, None)
            elif actions[key] != old.get(key) or settings[key] != self.options.get(index):
                self.options[index] = settings[key]
        self.routes.bind(context, **actions)
        self._sync_playback()

    def _dial(self, gesture):
        self.routes(gesture)

    def _dispatch(self, action, gesture):
        context, key = gesture.context, gesture.direction
        binding = self.contexts[context]
        settings = self.options[context, key]

        def current():
            return (self.contexts.get(context) is binding
                    and self.options.get((context, key)) is settings)

        def complete(result):
            if current():
                binding.last_result = result

        if action == PLAYLIST:
            self._start_playlist(context, binding, route=settings, valid=current)
        elif action == LIKE:
            if key in ("left", "right"):
                target = self._like_source()[1]
                if not target or target == self.last_rotation_like or not self.library or not self.library.confirmed:
                    return
                self.last_rotation_like = target
            self._toggle_like(context, binding, valid=current)
        elif isinstance(settings.options, VolumeOptions):
            self.controls.submit(action, settings, complete, current=current, ticks=gesture.steps)
        else:
            for _ in range(gesture.steps):
                self.controls.submit(action, settings, complete, current=current)

    def _forget_dial(self, context_id):
        for direction in self.routes.bindings.pop(context_id, {}):
            self.options.pop((context_id, direction), None)
        self._cancel_playlist_query(context_id)
        self.visual_inspectors.pop(context_id, None)
        self.spotify_inspectors.discard(context_id)
        self._sync_playback()

    def disconnect(self):
        self.waiting_like = None
        super().disconnect()
        if self.identity:
            self.identity.listeners.discard(self._identity_changed)
            self.identity.sync(False)
        self.routes.bindings.clear()
        self.options.clear()
        self.volume_reports.clear()
        if hasattr(self.volume, "sync"):
            self.volume.sync(False)
        self.media.cancel_command()
        self.scheduler.close()


class UnavailableVolume:
    """Sem provedor injetado, nunca delegar volume a GSMTC ou à conta."""
    available = False

    @staticmethod
    def subscribe_volume(notify):
        return lambda: None


class WindowsRuntime:
    """O transporte reutiliza a descoberta quando troca de conexão."""
    def __init__(self, media, manifest, memory, *, volume=None, visual=None, web=None):
        self.web = web
        self.media = media
        self.volume = volume if volume is not None else UnavailableVolume()
        self.visual = visual
        self.artwork = WindowsArtwork(media, http=web.http if web else None,
                                      clear=getattr(visual, "clear_media", None))
        self.manifest = manifest
        self.controls = PlaybackControls(media, memory, volume=self.volume)

    def session(self, send):
        return MediaSession(self.manifest, send, media=self.media, controls=self.controls,
                            volume=self.volume, visual=self.visual, lcd_enabled=self.visual is not None,
                            artwork=self.artwork, scheduler=AsyncScheduler(),
                            **(self.web.services() if self.web else {}))
