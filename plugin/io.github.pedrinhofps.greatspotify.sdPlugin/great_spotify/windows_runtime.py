"""Composição Windows para o transporte assíncrono. Sem abrir hosts ou contas."""
from contextlib import asynccontextmanager

from .controls import PlaybackControls
from .runtime import HostSession, load_manifest
from .scheduling import AsyncScheduler
from .volume_memory import VolumeMemory
from .windows_media import WindowsMedia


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


@asynccontextmanager
async def media_runtime():
    from .windows_native import WinRT, apartment

    with apartment():
        media = WindowsMedia(WinRT())
        media.start()
        try:
            yield WindowsRuntime(media, load_manifest(), VolumeMemory.local())
        finally:
            await media.aclose()
