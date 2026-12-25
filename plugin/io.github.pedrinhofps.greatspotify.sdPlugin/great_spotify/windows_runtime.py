"""Composição Windows para o transporte assíncrono. Sem abrir hosts ou contas."""

from uuid import UUID

from .controls import PlaybackControls
from .windows_artwork import WindowsArtwork
from .encoders import Routes, experimental_manifest
from .runtime import HostSession
from .scheduling import AsyncScheduler
from .settings import ACTION_PREFIX, read_settings, volume_method, VolumeOptions, MuteOptions


class MediaSession(HostSession):
    def __init__(self, manifest, *args, identity=None, **kwargs):
        self.identity = identity
        declared = experimental_manifest(manifest)
        self.routes = Routes(declared, self._dispatch)
        self.options = {}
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
        if self.connected:
            self._queue_library_update()
            self._queue_playlist_update()

    def _sync_playback(self):
        super()._sync_playback()
        self._sync_identity()

    def _library_target(self, state):
        if not self.identity:
            return super()._library_target(state)
        if target := self.identity.target(state):
            return "loading", target
        return ("unavailable" if not self.media.available else "unsupported"), None

    def _sync_identity(self):
        if self.identity and self.connected:
            wanted = (self.spotify_inspectors or self.like_previews or any(self._like_bindings())
                      or any("showLike" in style.flags and self._wide_state(options) is self.media.state
                             for _, options, style in self._wide_sources())
                      or any(o.uri for o, _ in self.playlists.targets.values())
                      or "internal" in self.volume.active)
            self.identity.sync(bool(wanted))

    def _spotify_command(self, context_id, payload):
        if self.identity and payload.get("operation") == "confirm-computer":
            if context_id in self.spotify_inspectors:
                self.identity.confirm(payload.get("ticket"), payload.get("generation"))
                self._spotify_status()
            return
        super()._spotify_command(context_id, payload)

    def receive(self, data):
        super().receive(data)
        if self.connected:
            self._sync_methods()

    def _sync_methods(self):
        if hasattr(self.volume, "select"):
            settings = [b.settings for b in self.contexts.values()] + list(self.options.values())
            methods = {volume_method(s) for s in settings
                       if s and isinstance(s.options, (VolumeOptions, MuteOptions))}
            for context, (_, _, method, _) in self.control_previews.items():
                if self._volume_action(self.visual_inspectors.get(context, "")):
                    methods.add(method)
            self.volume.select(methods)
        self._sync_identity()

    def bind_dial(self, context, direction, action, raw):
        """Rotas em memória por conexão. Editor e persistência ficam na 8G."""
        settings = read_settings(raw, action)
        if settings is None:
            raise ValueError("Ajustes de encoder inválidos.")
        routes = dict(self.routes.bindings.get(context, {}))
        routes[direction] = action
        self.routes.bind(context, **routes)
        self.options[context, direction] = settings
        self._sync_methods()

    def _dial(self, gesture):
        if gesture.context in self.routes.bindings:
            self.routes(gesture)
            return
        # Uma atribuição simples responde só ao gesto da própria ação.
        kind = gesture.action.removeprefix(ACTION_PREFIX)
        if {"volumeup": "right", "volumedown": "left", "mute": "press"}.get(kind) == gesture.direction:
            self._dispatch(gesture.action, gesture)

    def _dispatch(self, action, gesture):
        binding = self.contexts[gesture.context]
        settings = self.options.get((gesture.context, gesture.direction), binding.settings)

        def current():
            return (self.contexts.get(gesture.context) is binding
                    and self.options.get((gesture.context, gesture.direction), binding.settings) == settings)

        def complete(result):
            if current():
                binding.last_result = result

        for _ in range(gesture.steps):
            self.controls.submit(action, settings, complete, current=current)

    def _forget_dial(self, context_id):
        for direction in self.routes.bindings.pop(context_id, {}):
            self.options.pop((context_id, direction), None)

    def disconnect(self):
        super().disconnect()
        if self.identity:
            self.identity.listeners.discard(self._identity_changed)
            self.identity.sync(False)
        self.routes.bindings.clear()
        self.options.clear()
        if hasattr(self.volume, "select"):
            self.volume.select(set())
        self.media.cancel_command()
        self.scheduler.close()


class WindowsRuntime:
    """O transporte reutiliza a descoberta quando troca de conexão."""
    def __init__(self, media, manifest, memory, *, volume=None, visual=None, web=None):
        self.web = web
        self.media = media
        self.volume = volume
        self.visual = visual
        self.artwork = WindowsArtwork(media, http=web.http if web else None,
                                      clear=getattr(visual, "clear_media", None))
        self.manifest = manifest
        self.controls = PlaybackControls(media, memory, volume=volume)

    def session(self, send):
        return MediaSession(self.manifest, send, media=self.media, controls=self.controls,
                            volume=self.volume, visual=self.visual, lcd_enabled=self.visual is not None,
                            artwork=self.artwork, scheduler=AsyncScheduler(),
                            **(self.web.services() if self.web else {}))
