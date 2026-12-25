"""GSMTC em memória. Sem imports WinRT, Spotify, conta, volume ou host pessoal."""
import asyncio
from datetime import datetime, timedelta, timezone
import json
from types import SimpleNamespace as NS
import unittest
from unittest.mock import patch

from great_spotify import windows_media as wm
from great_spotify.mpris_state import Loop, Playback, PREFIX, SPOTIFY
from great_spotify.runtime import load_manifest
from great_spotify.services import CommandResult as R
from great_spotify.settings import ACTION_PREFIX, read_settings
from great_spotify.spotify_library import target_for
from great_spotify.windows_runtime import WindowsRuntime
from great_spotify.windows_state import application, Timeline

WALL = datetime(2026, 1, 1, tzinfo=timezone.utc)


def timeline(position=6, start=0, end=125, stamp=0):
    return NS(StartTime=timedelta(seconds=start), EndTime=timedelta(seconds=end),
              MinSeekTime=timedelta(seconds=start), MaxSeekTime=timedelta(seconds=end),
              LastUpdatedTime=WALL + timedelta(seconds=stamp), Position=timedelta(seconds=position))


async def settle():
    for _ in range(12):
        await asyncio.sleep(0)


class Events:
    def __init__(self):
        self.handlers = {}

    def __getattr__(self, name):
        if name.startswith("add_"):
            def add(receive):
                self.handlers[name[4:]] = receive
                return receive
            return add
        if name.startswith("remove_"):
            def remove(token):
                assert self.handlers.pop(name[7:]) is token
            return remove
        raise AttributeError(name)

    def emit(self, kind):
        self.handlers[kind + "Changed"](self, None)


class Session(Events):
    def __init__(self, source="Spotify.exe", status=5):
        super().__init__()
        self.SourceAppUserModelId = source
        self.info = NS(PlaybackStatus=status, IsShuffleActive=False, AutoRepeatMode=0, PlaybackRate=None,
                       Controls=NS(**{"Is" + key + "Enabled": True for key in
                           ("Play", "Pause", "PlayPauseToggle", "Previous", "Next", "PlaybackPosition",
                            "Repeat", "Shuffle")}))
        self.time = timeline()
        self.props = NS(Title="Faixa A", AlbumTitle="Álbum", Artist="Nome", Thumbnail=b"imagem")

    def GetPlaybackInfo(self):
        return self.info

    def GetTimelineProperties(self):
        return self.time


class Native(Events):
    def __init__(self, *sessions):
        super().__init__()
        self.sessions = sessions
        self.sent = []
        self.connects = self.covers = 0
        self.hold = self.block_cover = None
        self.behavior = "normal"

    async def connect(self):
        self.connects += 1
        if self.behavior == "offline":
            raise OSError()
        return self

    def GetSessions(self):
        return self.sessions

    identity = staticmethod(id)

    async def metadata(self, session):
        return session.props

    async def cover(self, reference, limit):
        self.covers += 1
        if self.block_cover:
            await self.block_cover.wait()
        return reference

    async def command(self, session, method, *args):
        self.sent.append((session, method, args))
        if self.hold:
            await self.hold.wait()
        if self.behavior == "fail":
            raise OSError(5, "negado")
        if self.behavior in ("ignore", "reject"):
            return self.behavior == "ignore"
        info = session.info
        if method == "TryTogglePlayPauseAsync":
            info.PlaybackStatus = 4 if info.PlaybackStatus == 5 else 5
        elif method in ("TryPlayAsync", "TryPauseAsync"):
            info.PlaybackStatus = 4 if method == "TryPlayAsync" else 5
        elif method.startswith("TrySkip"):
            session.props.Title += "+"
            session.emit("MediaProperties")
        elif method == "TryChangePlaybackPositionAsync":
            session.time.Position = timedelta(microseconds=args[0] // 10)
            session.time.LastUpdatedTime += timedelta(seconds=1)
            session.emit("TimelineProperties")
        elif method == "TryChangeShuffleActiveAsync":
            info.IsShuffleActive, = args
        elif method == "TryChangeAutoRepeatModeAsync":
            info.AutoRepeatMode, = args
        else:
            raise AssertionError(method)
        return True


class Normalization(unittest.TestCase):
    def test_ids(self):
        for value in ("Spotify", "Spotify.EXE", "SpotifyAB.SpotifyMusic_zpdnekdrzrea0!Spotify"):
            self.assertEqual(application(value), "spotify")
        for value in ("spotify.exe.fake", "Spotify.WebHelper", "chrome.spotify", "spotify.exe ", "", "Spotify!"):
            self.assertFalse(application(value).startswith("spotify"))

    def test_time_units_and_limits(self):
        line = Timeline.read(timeline(7.25, 5, 130))
        self.assertEqual(line.position, 2250000)
        self.assertEqual(line.ticks(0), 50000000)
        self.assertIsNone(line.ticks(-1))
        self.assertIsNone(line.ticks(125000001))
        self.assertIsNone(Timeline.read(timeline(end=0)).duration)

    def test_other_sources(self):
        for src, name in (("firefox.exe", "firefox"), ("Chrome", "chrome"), ("MSEdge.exe", "edge"),
                          ("VideoLAN.VLC", "vlc"), ("player.exe", "app.player-exe")):
            self.assertEqual(application(src), name)


class MediaTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.now = 1.0
        self.session = Session()
        self.native = Native(self.session)
        self.media = wm.WindowsMedia(self.native, clock=lambda: self.now, wall=WALL.timestamp)
        self.runtime = WindowsRuntime(self.media, load_manifest(), None)
        self.controls = self.runtime.controls
        self.controls.open()
        self.media.start()
        await settle()

    async def asyncTearDown(self):
        self.controls.close()
        await self.media.aclose()
        self.assertFalse(self.native.handlers)
        self.assertFalse(self.media._tasks)
        for player in self.native.sessions:
            self.assertFalse(player.handlers)

    def press(self, name, **settings):
        future = asyncio.get_running_loop().create_future()
        action = ACTION_PREFIX + name
        config = read_settings({"schemaVersion": 2, **settings} if settings else {}, action)
        self.controls.submit(action, config, future.set_result)
        return future

    def direct(self, method, *args):
        future = asyncio.get_running_loop().create_future()
        getattr(self.media, method)(*args, future.set_result)
        return future

    async def replace(self, *sessions):
        self.native.sessions = sessions
        self.native.emit("Sessions")
        await settle()

    async def test_shared_discovery_and_no_web_identity(self):
        self.media.start()
        self.assertEqual(self.native.connects, 1)
        state = self.media.state
        self.assertTrue(self.media.owner_for(state))
        self.assertEqual(state.player, SPOTIFY)
        self.assertEqual(state.track.title, "Faixa A")
        self.assertEqual((state.track.url, state.track.track_id), ("", ""))
        self.assertEqual(target_for(self.media, state), ("unsupported", None))

    async def test_multiple_and_wide_modes(self):
        browser = Session("Firefox.exe", 4)
        browser.props.Title = "YouTube"
        await self.replace(browser, self.session)
        self.assertFalse(browser.handlers)
        cancel = self.media.observe_players(lambda: None)
        await settle()
        select = self.media.display_state
        self.assertEqual(select("auto", "", ("spotify",)).player, SPOTIFY)
        self.assertEqual(select("follow", "", ()).player, PREFIX + "firefox")
        self.assertEqual(select("preferred", "firefox", ()).track.title, "YouTube")
        self.assertEqual(select("preferred", "youtube", ()).player, "")
        self.assertEqual(await self.press("next"), R.CONFIRMED)
        self.assertIs(self.native.sent[0][0], self.session)
        cancel()
        self.assertFalse(browser.handlers)

    async def test_no_fallback_or_multiple_spotify(self):
        other = Session("SpotifyAB.SpotifyMusic_zpdnekdrzrea0!Spotify")
        await self.replace(other, self.session)
        self.assertFalse(self.media.available)
        self.assertEqual(await self.press("playpause"), R.UNAVAILABLE)
        await self.replace(Session("Chrome.exe", 4), Session("Spotify.Helper"))
        self.assertEqual(await self.press("next"), R.UNAVAILABLE)
        self.assertFalse(self.native.sent)

    async def test_close_reopen_stale_events(self):
        old = self.media.state
        delayed = self.session.handlers["PlaybackInfoChanged"]
        await self.replace()
        self.assertFalse(self.session.handlers)
        self.assertFalse(self.media.available)
        await self.replace(Session())
        delayed()
        await settle()
        self.assertTrue(self.media.available)
        self.assertFalse(self.media.owner_for(old))
        self.assertIsNone(await self.media.read_cover(old.track.art_url))

    async def test_duplicate_events(self):
        changes = []
        self.media.subscribe(changes.append)
        for kind in ("Sessions", "Sessions"):
            self.native.emit(kind)
        for kind in ("MediaProperties", "MediaProperties", "TimelineProperties", "PlaybackInfo"):
            self.session.emit(kind)
        await settle()
        self.assertFalse(changes)
        self.assertEqual(len(self.session.handlers), 3)

    async def test_empty_metadata(self):
        self.session.props = None
        self.session.emit("MediaProperties")
        await settle()
        self.assertFalse(self.media.state.track.title)
        self.assertFalse(self.media.state.track.art_url)
        self.assertIsNone(await self.media.read_cover(""))

    async def test_cover_shared_and_invalidated(self):
        url = self.media.state.track.art_url
        read = self.media.read_cover
        self.assertEqual(await asyncio.gather(read(url), read(url)), [b"imagem"] * 2)
        self.session.emit("MediaProperties")
        await settle()
        self.assertEqual(await read(url), b"imagem")
        self.assertEqual(self.native.covers, 1)
        self.session.props.Thumbnail = None
        self.session.emit("MediaProperties")
        await settle()
        self.assertIsNone(await read(url))

    async def test_thumbnail_only_and_missing_stream(self):
        old = self.media.state.track.art_url
        self.session.props.Thumbnail = b"segunda"
        self.session.emit("MediaProperties")
        await settle()
        new = self.media.state.track.art_url
        self.assertNotEqual(old, new)
        self.assertIsNone(await self.media.read_cover(old))
        self.assertEqual(await self.media.read_cover(new), b"segunda")
        self.session.props.Title = "Novo vídeo"
        self.session.emit("MediaProperties")
        await settle()
        current = self.media.state.track.art_url
        self.assertIsNone(await self.media.read_cover(current))
        self.session.props.Thumbnail = b"nova"
        self.assertEqual(await self.media.read_cover(current, refresh=True), b"nova")

    async def test_late_cover(self):
        self.native.block_cover = asyncio.Event()
        task = asyncio.create_task(self.media.read_cover(self.media.state.track.art_url))
        await settle()
        self.session.props.Title = "Faixa B"
        self.session.emit("MediaProperties")
        await settle()
        self.native.block_cover.set()
        self.assertIsNone(await task)
        self.assertEqual(self.media.position_us(), 0)

    async def test_old_metadata_ignoring_cancel(self):
        entered = asyncio.Event()
        async def slow(session):
            if not entered.is_set():
                entered.set()
                try:
                    await asyncio.sleep(5)
                except asyncio.CancelledError:
                    return NS(Title="velha", Artist="", AlbumTitle="", Thumbnail=None)
            return session.props
        self.native.metadata = slow
        self.session.emit("MediaProperties")
        await entered.wait()
        self.session.props.Title = "nova"
        self.session.emit("MediaProperties")
        await settle()
        self.assertEqual(self.media.state.track.title, "nova")

    async def test_position_pause_resume_rate_and_clamp(self):
        for status, now, expected in ((4, 3, 10), (5, 11, 10), (4, 12, 12), (4, 100, 125)):
            self.session.info.PlaybackRate = 2.0
            self.session.info.PlaybackStatus = status
            self.session.emit("PlaybackInfo")
            await settle()
            self.now = now
            self.assertEqual(self.media.position_us(), expected * 1000000)

    async def test_late_timeline_and_unknown_duration(self):
        for sample, expected in ((timeline(20, stamp=2), 20), (timeline(1, stamp=1), 20),
                                 (timeline(-1, end=0, stamp=3), 0)):
            self.session.time = sample
            self.session.emit("TimelineProperties")
            await settle()
            self.assertEqual(self.media.position_us(), expected * 1000000)
        self.assertIsNone(self.media.state.track.duration_us)
        self.assertEqual(await self.direct("seek", 1), R.UNSUPPORTED)

    async def test_playback_age(self):
        self.session.info.PlaybackStatus = 4
        self.session.time = timeline(10, stamp=1)
        self.media.wall = lambda: WALL.timestamp() + 3
        self.session.emit("TimelineProperties")
        await settle()
        self.assertEqual(self.media.position_us(), 12000000)

    async def test_quick_clicks_and_skips(self):
        results = await asyncio.gather(*(self.press(name) for name in ("playpause", "playpause", "next", "next")))
        self.assertEqual(results, [R.CONFIRMED] * 4)
        self.assertEqual(self.media.state.playback, Playback.PAUSED)
        self.assertEqual(self.media.state.track.title, "Faixa A++")
        self.assertEqual(len(self.native.sent), 4)

    async def test_previous_threshold(self):
        self.assertEqual(await self.press("previous", previousMode="threshold", restartThresholdSeconds=6), R.CONFIRMED)
        self.assertEqual(self.native.sent[-1][2], (0,))
        self.assertEqual(await self.press("previous", previousMode="threshold", restartThresholdSeconds=6), R.CONFIRMED)
        self.assertEqual(self.native.sent[-1][1], "TrySkipPreviousAsync")

    async def test_seek_and_restart(self):
        self.assertEqual(await self.direct("seek", -2000000), R.CONFIRMED)
        self.assertEqual(self.native.sent[-1][2], (40000000,))
        self.assertEqual(await self.direct("set_position", 200000000), R.INVALID)
        self.assertEqual(await self.press("previous", previousMode="restart"), R.CONFIRMED)
        self.assertEqual(self.media.position_us(), 0)

    async def test_no_interval(self):
        self.session.time = None
        self.session.emit("TimelineProperties")
        await settle()
        self.assertEqual(await self.press("previous", previousMode="threshold"), R.NO_POSITION)
        self.assertEqual(await self.press("previous", previousMode="restart"), R.UNSUPPORTED)

    async def test_modes_and_external_events(self):
        self.assertEqual(await asyncio.gather(self.press("shuffle"), self.press("shuffle")), [R.CONFIRMED] * 2)
        self.session.info.IsShuffleActive = True
        self.session.info.AutoRepeatMode = 2
        self.session.emit("PlaybackInfo")
        await settle()
        self.assertTrue(self.media.state.shuffle)
        self.assertIs(self.media.state.loop, Loop.ALL)
        await asyncio.gather(self.press("repeat", repeatOrder=["Playlist", "None"]),
                             self.press("repeat", repeatMode="one"), self.press("repeat", repeatMode="all"))
        self.assertEqual([call[2] for call in self.native.sent], [(True,), (False,), (0,), (1,), (2,)])

    async def test_check_capabilities_before_write(self):
        info = self.session.info
        info.Controls.IsNextEnabled = False
        info.Controls.IsPlayPauseToggleEnabled = False
        info.IsShuffleActive = None
        info.AutoRepeatMode = None
        self.session.emit("PlaybackInfo")
        await settle()
        for name in ("volumeup", "volumedown", "mute"):
            self.assertEqual(await self.press(name), R.UNAVAILABLE)
        for name in ("next", "shuffle", "repeat"):
            self.assertEqual(await self.press(name), R.UNSUPPORTED)
        self.assertFalse(self.native.sent)
        self.assertEqual(await self.press("playpause"), R.CONFIRMED)
        self.assertEqual(self.native.sent[0][1], "TryPlayAsync")

    async def test_rejected_ignored_denied(self):
        with patch.object(wm, "CONFIRM_SECONDS", 0.01):
            for behavior, result in (("reject", R.FAILED), ("ignore", R.UNCONFIRMED), ("fail", R.DENIED)):
                self.native.behavior = behavior
                self.assertEqual(await self.press("next"), result)
        self.assertEqual(len(self.native.sent), 3)

    async def test_timeout_no_replay(self):
        self.native.hold = asyncio.Event()
        with patch.object(wm, "COMMAND_TIMEOUT", 0.02):
            self.assertEqual(await self.press("next"), R.TIMEOUT)
        self.native.hold.set()
        self.assertEqual(len(self.native.sent), 1)

    async def test_lost_target_discards_queue(self):
        self.native.hold = asyncio.Event()
        work = [self.press("playpause"), self.press("next")]
        await settle()
        await self.replace(Session())
        self.assertEqual(await asyncio.gather(*work), [R.STALE, R.STALE])
        self.assertEqual(len(self.native.sent), 1)

    async def test_revalidate_before_dispatch(self):
        request = self.press("next")
        self.native.sessions = [Session("VLC.exe")]
        self.assertEqual(await request, R.STALE)
        self.assertFalse(self.native.sent)

    async def test_track_change_during_seek(self):
        self.native.hold = asyncio.Event()
        request = self.direct("set_position", 4000000)
        await settle()
        self.session.props.Title = "B"
        self.session.emit("MediaProperties")
        await settle()
        self.native.hold.set()
        self.assertEqual(await request, R.STALE)

    async def test_failed_discovery_reconnects(self):
        await self.media.aclose()
        self.native.behavior = "offline"
        with patch.object(wm, "RETRY_SECONDS", 0.02):
            self.media.start()
            await settle()
            self.assertFalse(self.media.available)
            self.native.behavior = "normal"
            await asyncio.sleep(0.06)
        self.assertTrue(self.media.available)

    async def test_cleanup_repeated(self):
        for _ in range(20):
            await self.media.aclose()
            self.assertFalse(self.session.handlers or self.native.handlers or self.media._tasks)
            self.media.start()
            await settle()
        self.assertEqual(len(self.session.handlers), 3)

    async def test_context_lifecycle(self):
        host = self.runtime.session(lambda message: True)
        self.assertTrue(host.open("laboratório"))
        def send(event, key):
            host.receive(json.dumps(dict(action=ACTION_PREFIX + "next", context=key, event=event, payload={})).encode())
        self.native.hold = asyncio.Event()
        for key in ("a", "b", "c"):
            for event in ("willAppear", "keyDown", "keyDown", "keyUp"):
                send(event, key)
        send("willDisappear", "b")
        await settle()
        self.native.hold.set()
        await asyncio.sleep(0.05)
        self.assertEqual(len(self.native.sent), 2)
        self.assertEqual(host.contexts["c"].last_result, R.CONFIRMED)
        host.disconnect()
        self.assertFalse(host.scheduler.handles)

    async def test_disconnect_cancels_command(self):
        host = self.runtime.session(lambda message: True)
        host.open("laboratório")
        self.native.hold = asyncio.Event()
        pending = self.press("next")
        queued = self.press("previous")
        await settle()
        host.disconnect()
        self.assertEqual(await asyncio.gather(pending, queued), [R.CANCELLED, R.CANCELLED])
        self.assertEqual(len(self.native.sent), 1)

    async def test_new_timeline_before_metadata(self):
        self.session.time = timeline(0, stamp=1)
        self.session.emit("TimelineProperties")
        await settle()
        self.session.props.Title = "B"
        self.session.emit("MediaProperties")
        await settle()
        self.assertEqual(self.media.state.track.duration_us, 125000000)
        self.assertEqual(await self.direct("set_position", 5000000), R.CONFIRMED)

    async def test_timeline_after_track_discards_previous(self):
        self.session.props.Title = "B"
        self.session.emit("MediaProperties")
        await settle()
        self.session.emit("TimelineProperties")
        await settle()
        self.assertEqual(self.media.position_us(), 0)
        self.assertFalse(self.media.state.capabilities.allows("Seek"))
        self.session.time = timeline(2, stamp=1)
        self.session.emit("TimelineProperties")
        await settle()
        self.assertEqual(self.media.position_us(), 2000000)

    async def test_transport_uses_same_media_after_reconnection(self):
        from websockets.asyncio.server import serve
        from great_spotify.async_transport import serve_host
        count = []
        async def server(socket):
            count.append(await socket.recv())
            for event in ("willAppear", "keyDown", "keyUp"):
                await socket.send(json.dumps(dict(event=event, action=ACTION_PREFIX + "next",
                                                  context="a", payload={})))
            while len(self.native.sent) < len(count):
                await asyncio.sleep(0.005)
            await socket.close(code=1011 if len(count) == 1 else 1000)

        async with serve(server, "127.0.0.1", 0) as listener:
            port = listener.sockets[0].getsockname()[1]
            await asyncio.wait_for(serve_host(port, "lab", self.runtime.session, delay=0), 5)
        self.assertEqual(len(self.native.sent), 2)
        self.assertEqual(self.native.connects, 1)
