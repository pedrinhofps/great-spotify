"""Entrada do plugin e verificação local de dependências."""

import argparse
import logging
import signal
import sys

from .diagnostics import missing_dependencies
from .protocol import valid_id

USAGE = "Use --diagnostico ou inicie o plugin pelo Taurilanzi."


def host_options(argv: list[str]) -> argparse.Namespace | None:
    parser = argparse.ArgumentParser(add_help=False, allow_abbrev=False, exit_on_error=False)
    parser.add_argument("-port", type=int)
    parser.add_argument("-pluginUUID")
    parser.add_argument("-registerEvent")
    parser.add_argument("-info")
    try:
        options, unknown = parser.parse_known_args(argv)
    except argparse.ArgumentError:
        return None
    if (
        unknown
        or options.port is None
        or not 0 < options.port <= 65535
        or not valid_id(options.pluginUUID)
        or options.registerEvent != "registerPlugin"
    ):
        return None
    return options


def main(argv: list[str]) -> int:
    diagnostic = argv == ["--diagnostico"]
    if argv == ["--help"]:
        print(USAGE)
        return 0
    options = None if diagnostic else host_options(argv)
    if not diagnostic and options is None:
        print(f"Argumentos do host inválidos. {USAGE}", file=sys.stderr)
        return 2

    from .services import Unavailable, platform
    try:
        providers = platform()
        providers.require("media")
        if providers.name == "win32":
            # A entrada completa continua bloqueada até a composição dos demais serviços.
            providers.require("volume")
            providers.require("vault")
    except Unavailable as error:
        print(error, file=sys.stderr)
        return 1

    missing = missing_dependencies()
    if missing:
        print("Dependências ausentes ou incompatíveis. " + ", ".join(missing), file=sys.stderr)
        return 1
    if diagnostic:
        print("Dependências do Great Spotify disponíveis.")
        return 0

    from gi.repository import GLib

    from .controls import PlaybackControls
    from .mpris import MprisService
    from .mpris_bus import SessionBus, schedule
    from .playlist_memory import PlaylistMemory
    from .render import VisualEngine
    from .runtime import load_manifest
    from .spotify_api import SpotifyApi
    from .spotify_http import SpotifyHttp
    from .spotify_library import SpotifyLibrary
    from .spotify_session import SpotifySession
    from .spotify_playlists import SpotifyPlaylists, local_playback
    from .transport import SoupHost
    from .visual_assets import AssetStore
    from .volume_memory import VolumeMemory

    logging.basicConfig(level=logging.INFO, format="Great Spotify · %(message)s")
    loop = GLib.MainLoop()
    media = MprisService(SessionBus(), schedule)
    controls = PlaybackControls(media, VolumeMemory.local())
    spotify_http = SpotifyHttp()
    spotify = SpotifySession(spotify_http)
    spotify_api = SpotifyApi(spotify, spotify_http)
    library = SpotifyLibrary(spotify_api, spotify, schedule)
    playlists = SpotifyPlaylists(spotify_api, spotify, PlaylistMemory.local(), local=lambda: local_playback(media))
    host = SoupHost(options.port, options.pluginUUID, load_manifest(), loop.quit, media=media,
                    controls=controls, visual=VisualEngine(AssetStore.local()), lcd_enabled=True,
                    spotify=spotify, library=library, playlists=playlists)
    for signum in (signal.SIGINT, signal.SIGTERM):
        GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signum, loop.quit)
    try:
        host.start()
        spotify.initialize()
        media.start()
        loop.run()
    finally:
        try:
            host.close()
        finally:
            library.close()
            spotify_api.close()
            spotify.close()
            media.stop()
    return 0 if host.registered else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
