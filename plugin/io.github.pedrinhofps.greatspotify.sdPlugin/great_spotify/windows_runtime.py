"""Composição Windows para o transporte assíncrono. Sem abrir hosts ou contas."""

from .controls import PlaybackControls
from .runtime import HostSession
from .scheduling import AsyncScheduler


class MediaSession(HostSession):
    def disconnect(self):
        super().disconnect()
        self.media.cancel_command()
        self.scheduler.close()


class WindowsRuntime:
    """O transporte reutiliza a descoberta quando troca de conexão."""
    def __init__(self, media, manifest, memory):
        self.media = media
        self.manifest = manifest
        self.controls = PlaybackControls(media, memory)

    def session(self, send):
        return MediaSession(self.manifest, send, media=self.media, controls=self.controls,
                            scheduler=AsyncScheduler())
