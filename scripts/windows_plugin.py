"""Entrada nativa do Taurilanzi. O WebSocket controla a vida do processo."""
import asyncio
from contextlib import asynccontextmanager
import os
import sys

from great_spotify.__main__ import host_options
from great_spotify.async_transport import serve_host
from great_spotify.windows_native import apartment, media_runtime
from windows_fonts import configure


@asynccontextmanager
async def runtime():
    if "TAURILANZI_NO_DOCK" in os.environ and os.environ.get("GREAT_SPOTIFY_OFFLINE") == "1":
        # Teste do pacote real sem descoberta, conta ou acesso ao mixer.
        with apartment():
            from great_spotify.render import VisualEngine
            from great_spotify.runtime import load_manifest
            from great_spotify.visual_assets import AssetStore
            from great_spotify.windows_media import WindowsMedia
            from great_spotify.windows_methods import VolumeMethods
            from great_spotify.windows_runtime import WindowsRuntime

            media = WindowsMedia(None)
            try:
                yield WindowsRuntime(media, load_manifest(), None, volume=VolumeMethods(None),
                                     visual=VisualEngine(AssetStore.local()))
            finally:
                await media.aclose()
    else:
        async with media_runtime(authenticated=True) as active:
            yield active


async def launch(options, create):
    async with create() as active:
        if options.pluginUUID != active.manifest["UUID"]:
            return 2
        await serve_host(options.port, options.pluginUUID, active.session)
    return 0


def main(create=runtime):
    options = host_options(sys.argv[1:])
    if not options or options.pluginUUID != "io.github.pedrinhofps.greatspotify":
        return 2
    try:
        configure(windows=True)
        return asyncio.run(launch(options, create))
    except Exception as error:
        # Nunca registrar -info, pacotes do host ou conteúdo de exceções.
        if sys.stderr is not None:
            print("Great Spotify:", type(error).__name__, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
