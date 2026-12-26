"""Serviços Spotify por processo, preservados ao reconectar o WebSocket."""
from .playlist_memory import PlaylistMemory
from .scheduling import AsyncScheduler
from .spotify_api import SpotifyApi
from .spotify_library import SpotifyLibrary
from .spotify_playlists import SpotifyPlaylists
from .spotify_session import SpotifySession
from .windows_http import SpotifyHttp
from .windows_identity import LocalIdentity
from .windows_oauth import Authorization
from .windows_vault import WindowsStore


class WindowsWeb:
    def __init__(self, media, *, store=None, http=None, authorize=Authorization, hostname=None):
        self.scheduler = AsyncScheduler()
        self.store = store or WindowsStore()
        self.http = http or SpotifyHttp()
        self.session = SpotifySession(self.http, self.store, self.store, authorize, scheduler=self.scheduler)
        self.api = SpotifyApi(self.session, self.http, scheduler=self.scheduler)
        self.library = SpotifyLibrary(self.api, self.session, self.later)
        self.identity = LocalIdentity(self.api, media, self.library, hostname=hostname)
        self.api.on_result = self.identity.observe_result
        self.library.identity = self.identity
        self.playlists = SpotifyPlaylists(self.api, self.session, PlaylistMemory.local(),
                                         later=lambda ms, fn: self.later(ms / 1000, fn),
                                         local=self.identity.local)
        self.playlists.identity = self.identity
        self.session.initialize()

    def later(self, seconds, callback):
        handle = self.scheduler.timeout_add(round(seconds * 1000), callback)
        return lambda: self.scheduler.source_remove(handle)

    def services(self):
        return dict(spotify=self.session, library=self.library, playlists=self.playlists, identity=self.identity)

    async def aclose(self):
        self.identity.close()
        self.session.on_change = self.library.on_change = self.playlists.on_change = lambda: None
        self.playlists.reset()
        self.library.close()
        self.api.close()
        self.session.close()
        await self.http.aclose()
        await self.store.aclose()
        self.scheduler.close()
