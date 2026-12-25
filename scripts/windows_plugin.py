"""Entrada nativa do Taurilanzi. O WebSocket controla a vida do processo."""
import asyncio
import sys

from great_spotify.__main__ import host_options
from great_spotify.async_transport import serve_host
from great_spotify.windows_native import media_runtime
from windows_fonts import configure


def runtime():
    return media_runtime(authenticated=True)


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
