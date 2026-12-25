"""Ensaio opt-in. SMTC manual, sem fonte de áudio. Nunca usar o player em foco."""
import asyncio
from contextlib import ExitStack
import ctypes
from datetime import timedelta
import uuid

from win32more.Windows.Media import (
    ISystemMediaTransportControls as Controls, ISystemMediaTransportControls2 as Modes,
    MediaPlaybackStatus as Status, SystemMediaTransportControlsTimelineProperties as Timeline,
)
from win32more.Windows.Media.Playback import IMediaPlaybackCommandManager as Commands, MediaPlayer
from great_spotify.mpris_state import Loop
from great_spotify.windows_media import WindowsMedia
from great_spotify.windows_native import WinRT, apartment


def flag(obj, name, value, interface=Controls):
    # O atalho COM de ctypes com booleano final falha em libffi UCRT64.
    # Usar assinatura fixa com this e slot da própria projeção, só na fixture.
    ptr = obj.as_(interface)
    slot = getattr(interface, "put_" + name)._vtbl_index
    table = ctypes.cast(ptr, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p)))[0]
    setter = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, ctypes.c_bool)
    hr = setter(table[slot])(ptr, value)
    if hr < 0:
        raise OSError(hr)


class Fixture:
    def __init__(self, stack):
        player = MediaPlayer()
        stack.callback(player.Close)
        flag(player.CommandManager, "IsEnabled", False, Commands)
        self.controls = c = player.SystemMediaTransportControls
        self.marker = "Great Spotify QA " + uuid.uuid4().hex + " "
        self.index = 0
        self.events = []
        self.loop = asyncio.get_running_loop()
        for name, field in (("ButtonPressed", "Button"), ("PlaybackPositionChangeRequested", "RequestedPlaybackPosition"),
                            ("AutoRepeatModeChangeRequested", "RequestedAutoRepeatMode"),
                            ("ShuffleEnabledChangeRequested", "RequestedShuffleEnabled")):
            def receive(_, args, key=field):
                self.loop.call_soon_threadsafe(self.update, key, getattr(args, key))
            token = getattr(c, "add_" + name)(receive)
            stack.callback(getattr(c, "remove_" + name), token)
        for key in ("Play", "Pause", "Next", "Previous"):
            flag(c, "Is" + key + "Enabled", True)
        self.track()
        self.position(timedelta(seconds=6))
        c.AutoRepeatMode = 0
        flag(c, "ShuffleEnabled", False, Modes)
        flag(c, "IsEnabled", True)
        stack.callback(flag, c, "IsEnabled", False)
        c.PlaybackStatus = Status.Paused

    def track(self):
        updater = self.controls.DisplayUpdater
        updater.Type = 1
        updater.MusicProperties.Title = self.marker + str(self.index)
        updater.Update()

    async def publish(self, data, duration, position):
        """Apenas no produtor local, sem arquivo ou fonte de áudio."""
        from win32more.Windows.Storage.Streams import (
            DataWriter, InMemoryRandomAccessStream, RandomAccessStreamReference,
        )
        from great_spotify.windows_native import operation

        stream = InMemoryRandomAccessStream()
        writer = DataWriter.CreateDataWriter(stream.GetOutputStreamAt(0))
        try:
            writer.WriteBytes(bytearray(data))
            if await operation(writer.StoreAsync()) != len(data):
                raise ValueError("Miniatura incompleta.")
            await operation(writer.FlushAsync())
        finally:
            writer.Close()
        self.index += 1
        updater = self.controls.DisplayUpdater
        updater.Type = 1
        updater.MusicProperties.Title = self.marker + str(self.index)
        updater.MusicProperties.Artist = "Estúdio de teste"
        updater.Thumbnail = RandomAccessStreamReference.CreateFromStream(stream)
        updater.Update()
        self.stream = stream
        self.position(timedelta(seconds=position), duration)

    def position(self, value, duration=240):
        timeline = Timeline()
        timeline.StartTime = timeline.MinSeekTime = timedelta()
        timeline.EndTime = timeline.MaxSeekTime = timedelta(seconds=duration)
        timeline.Position = value
        self.controls.UpdateTimelineProperties(timeline)

    def update(self, key, value):
        self.events.append(key)
        if key == "Button":
            if value in (0, 1):
                self.controls.PlaybackStatus = Status.Playing if value == 0 else Status.Paused
            elif value in (6, 7):
                self.index += 1 if value == 6 else -1
                self.track()
                self.position(timedelta())
        elif key == "RequestedPlaybackPosition":
            self.position(value)
        elif key == "RequestedAutoRepeatMode":
            self.controls.AutoRepeatMode = value
        else:
            flag(self.controls, "ShuffleEnabled", value, Modes)


class OnlyFixture(WinRT):
    """Isolar a fixture antes de ligá-la à fila de teste. Nenhuma enumeração pessoal no serviço."""
    def __init__(self, fixture, session):
        self.fixture = fixture
        self.session = session
        self.key = self.identity(session)

    async def connect(self):
        return self

    def GetSessions(self):
        return [self]

    SourceAppUserModelId = "spotify.exe"  # apenas o dublê dentro deste teste

    def __getattr__(self, name):
        return getattr(self.session, name)

    def add_SessionsChanged(self, callback):
        pass

    def remove_SessionsChanged(self, token):
        pass

    async def command(self, session, method, *args):
        target = self.session
        if (session is not self or target.SourceAppUserModelId.casefold() not in (
                "python.exe", "greatspotifyqa.exe")
                or self.identity(target) != self.key
                or (await self.metadata(target)).Title != self.fixture.marker + str(self.fixture.index)):
            raise RuntimeError("Destino sintético perdido.")
        print(method, end=" ")
        return await super().command(target, method, *args)


async def run(stack):
    native = WinRT()
    manager = await native.connect()
    old = list(manager.GetSessions())
    fixture = Fixture(stack)
    await asyncio.sleep(0.8)
    candidates = [s for s in manager.GetSessions() if s.SourceAppUserModelId.casefold() == "python.exe"
                  and all(native.identity(s) != native.identity(p) for p in old)
                  and (await native.metadata(s)).Title == fixture.marker + "0"]
    if len(candidates) != 1:
        raise RuntimeError("Sessão de teste não identificada de forma inequívoca.")
    media = WindowsMedia(OnlyFixture(fixture, candidates[0]))
    media.start()
    try:
        await asyncio.sleep(0.2)
        if not media.available:
            raise RuntimeError("Sessão sintética indisponível.")
        for name, args in (("play_pause", ()), ("play_pause", ()), ("next", ()), ("previous", ()),
                           ("set_position", (20_000_000,)), ("seek", (-5_000_000,)), ("set_position", (0,)),
                           ("set_shuffle", (True,)), ("set_loop", (Loop.ALL,)), ("set_loop", (Loop.ONE,)),
                           ("set_loop", (Loop.OFF,))):
            events = len(fixture.events)
            future = asyncio.get_running_loop().create_future()
            getattr(media, name)(*args, future.set_result)
            result = await asyncio.wait_for(future, 7)
            print(name, result.name, "eventos", len(fixture.events) - events)
            if result.name != "CONFIRMED" or len(fixture.events) - events != 1:
                raise RuntimeError("Operação sintética sem confirmação individual.")
            await asyncio.sleep(0.12)
    finally:
        await media.aclose()


if __name__ == "__main__":
    with apartment(), ExitStack() as stack:
        asyncio.run(run(stack))
