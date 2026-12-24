"""Projeção GSMTC sobre WinRT. Somente o adaptador nativo importa win32more."""
from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager, contextmanager, suppress
import ctypes

# A projeção Foundation já exporta a interface COM base. Importar toda
# Win32.System.Com apenas pelo IID acrescentava 65 módulos no UCRT64.
from win32more.Windows.Foundation import IAsyncInfo, IClosable, IUnknown
from win32more.Windows.Media.Control import GlobalSystemMediaTransportControlsSessionManager
from win32more.Windows.Storage.Streams import DataReader, IRandomAccessStream


@contextmanager
def apartment():
    """Manter o MTA vivo até cancelar e drenar as tarefas da sessão."""
    runtime = ctypes.WinDLL("combase.dll")
    result = runtime.RoInitialize(1)
    if result < 0:
        raise OSError(result, "Falha ao inicializar o WinRT.")
    try:
        yield
    finally:
        runtime.RoUninitialize()


async def operation(request):
    # A projeção padrão conclui o Future mesmo após cancelamento. Trazer
    # GetResults para o laço proprietário e ignorar notificações tardias.
    loop = asyncio.get_running_loop()
    ready = loop.create_future()

    def wake():
        if not ready.done():
            ready.set_result(None)

    def completed(*_):
        with suppress(RuntimeError):
            loop.call_soon_threadsafe(wake)

    request.Completed = completed
    try:
        await ready
        return request.GetResults()
    except asyncio.CancelledError:
        with suppress(OSError):
            request.as_(IAsyncInfo).Cancel()
        raise


class WinRT:
    async def connect(self):
        return await operation(GlobalSystemMediaTransportControlsSessionManager.RequestAsync())

    @staticmethod
    def identity(session):
        # Comparar IUnknown enquanto o registro mantém o objeto original vivo.
        return session.as_(IUnknown).value

    @staticmethod
    async def metadata(session):
        return await operation(session.TryGetMediaPropertiesAsync())

    @staticmethod
    async def command(session, method, *args):
        return await operation(getattr(session, method)(*args))

    @staticmethod
    async def cover(reference, limit):
        raw = await operation(reference.OpenReadAsync())
        if not raw:
            return None
        try:
            stream = raw.as_(IRandomAccessStream)
            size = stream.Size
            if not 0 < size <= limit:
                return None
            reader = DataReader.CreateDataReader(stream.GetInputStreamAt(0))
            try:
                data = bytearray()
                while len(data) < size:
                    count = await operation(reader.LoadAsync(min(size - len(data), 65536)))
                    if not count:
                        return None
                    part = bytearray(count)
                    reader.ReadBytes(part)
                    data.extend(part)
                return bytes(data)
            finally:
                reader.Close()
        finally:
            raw.as_(IClosable).Close()


@asynccontextmanager
async def media_runtime(*, api=None, resolve=None, authenticated=False):
    # Entrar em MTA antes de importar os módulos que carregam GDK/GI.
    with apartment():
        from .runtime import load_manifest
        from . import storage
        from .windows_volume import WindowsVolume
        from .windows_methods import VolumeMethods
        from .render import VisualEngine
        from .visual_assets import AssetStore
        from .windows_media import WindowsMedia
        from .windows_runtime import WindowsRuntime

        media = WindowsMedia(WinRT())
        directory = storage.directory("state")
        web = None
        if authenticated:
            from .windows_web import WindowsWeb
            web = WindowsWeb(media)
            api, resolve = web.api, web.identity

        def mixer():
            from .windows_audio import CoreAudio
            return WindowsVolume(CoreAudio(), directory)

        def internal():
            from .windows_connect import ConnectVolume
            return ConnectVolume(api, media, resolve, directory)

        volume = VolumeMethods(mixer, internal if api and resolve else None)
        media.start()
        try:
            yield WindowsRuntime(media, load_manifest(), None, volume=volume, web=web,
                                 visual=VisualEngine(AssetStore.local()))
        finally:
            volume.close()
            if web:
                await web.aclose()
            await media.aclose()
