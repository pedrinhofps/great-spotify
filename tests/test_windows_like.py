"""Curtir e Wide Key no mesmo runtime. GSMTC, host e HTTP inteiramente simulados."""
from collections import deque
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import time
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

if sys.platform != "win32":
    raise unittest.SkipTest("Serviços Windows")

from great_spotify.like_visual import LIKE_DEFAULT
from great_spotify.playlist_memory import PlaylistMemory
from great_spotify.render import VisualEngine
from great_spotify.runtime import load_manifest
from great_spotify.spotify_credentials import ConnectionConfig, Tokens
from great_spotify.spotify_library import TOGGLE
from great_spotify.spotify_models import HttpResult
from great_spotify.visual_assets import AssetStore
from great_spotify.windows_identity import READ_PLAYER
from great_spotify.windows_media import WindowsMedia
from great_spotify.windows_runtime import WindowsRuntime
from great_spotify.windows_vault import WindowsStore
from great_spotify.windows_web import WindowsWeb
from scripts.windows_display_lab import dock, event, placement, until
from test_windows_media import Native, Session, settle, timeline

PLAYLIST = {"type": "playlist", "uri": "spotify:playlist:" + "p"*22}


class LibraryHttp:
    dispatch_guard = True

    def __init__(self):
        self.device = dict(id="pc", type="Computer", name="PC", is_active=True,
                           is_restricted=False, is_private_session=False)
        self.saved = set()
        self.reads, self.writes = [], []
        self.responses = deque()
        self.write_error = ""
        self.apply = True

    def request(self, method, url, done, *, body, before_send=None, **kwargs):
        parts = urlsplit(url)
        path = parts.path
        assert body is None
        if path == "/v1/me":
            data = dict(type="user", account_id="lab")
        elif path == "/v1/me/player/devices":
            data = dict(devices=[self.device])
        elif path == "/v1/me/player":
            data = dict(self.player, item=self.player["item"].copy())
        else:
            query = parse_qs(parts.query)
            assert list(query) == ["uris"]
            uri, = query["uris"]
            if path == "/v1/me/library/contains":
                self.reads.append(uri)
                data = [uri in self.saved]
            else:
                assert path == "/v1/me/library" and method in ("PUT", "DELETE")
                def send():
                    if not before_send():
                        done(HttpResult(error="cancelled"))
                        return
                    self.writes.append((method, uri))
                    if self.write_error:
                        done(HttpResult(error=self.write_error, status=403))
                        return
                    if self.apply:
                        (self.saved.add if method == "PUT" else self.saved.discard)(uri)
                    done(HttpResult(status=200 if method == "PUT" else 204))
                self.responses.append(send)
                return
        assert method == "GET"
        self.responses.append(lambda: done(HttpResult(data=data, status=200)))

    async def flush(self):
        for _ in range(12):
            await settle()
            if not self.responses:
                return
            self.responses.popleft()()
        raise AssertionError("Requisições pendentes")

    async def aclose(self):
        pass


class LikeLab(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.player = Session(status=4)
        self.player.time = timeline(position=0)
        self.player.props.Thumbnail = None
        self.media = WindowsMedia(Native(self.player), clock=lambda: 0, wall=lambda: 0)
        self.media.start()
        self.addAsyncCleanup(self.media.aclose)
        await settle()
        self.http = LibraryHttp()
        with patch.object(PlaylistMemory, "local", return_value=PlaylistMemory(root / "positions")):
            self.web = WindowsWeb(self.media, store=WindowsStore(root / "account"), http=self.http, hostname="PC")
        self.addAsyncCleanup(self.web.aclose)
        session = self.web.session
        await until(lambda: not session.busy)
        session.config = ConnectionConfig("0"*32)
        session.tokens = Tokens("test", "test", time.time()+3600, READ_PLAYER | TOGGLE)
        session.state = "connected"
        self.link = self.web.identity
        self.library = self.web.library
        runtime = WindowsRuntime(self.media, load_manifest(), None, web=self.web,
                                 visual=VisualEngine(AssetStore(root / "assets")))
        self.output = []
        self.host = runtime.session(lambda packet: self.output.append(packet) or True)
        self.host.open("lab")
        self.addCleanup(self.host.disconnect)
        self.send(dock())
        self.send(placement("like", "like"))
        self.send(placement("widekey", "wide", visual=dict(schemaVersion=1, showLike=True)))

    def confirm(self):
        generation = self.web.session.generation
        self.assertTrue(self.link.confirm(self.link.ticket, generation))
        self.library.confirm("lab", generation)

    def send(self, packet):
        self.host.receive(json.dumps(packet).encode())

    def press(self):
        for kind in ("keyDown", "keyUp"):
            self.send(event("like", "like", kind))

    async def track(self, letter, context=None, *, artist="Nome", credits=("Nome",)):
        self.uri = "spotify:track:" + letter*22
        title = "Faixa " + letter
        self.player.props.Title, self.player.props.Artist = title, artist
        item = dict(name=title, artists=[dict(name=a) for a in credits], album=dict(name="Álbum"),
                    type="track", id=letter*22, uri=self.uri, duration_ms=125000, is_local=False)
        self.http.player = dict(item=item, device=self.http.device, is_playing=True,
                                currently_playing_type="track", progress_ms=0, context=context)
        self.player.emit("MediaProperties")
        await settle()

    async def resolve(self):
        self.link.timer.cancel()
        self.link._refresh()
        await self.http.flush()

    def diagnostic(self):
        return next(packet["payload"]["spotifyConnection"]["diagnostic"]
                    for packet in reversed(self.output) if "spotifyConnection" in packet.get("payload", {}))

    def check_display(self, liked):
        binding = self.host.contexts["wide"]
        cfg = binding.settings
        wide, _ = self.host._wide_frame(("wide", False), self.media.state, cfg.wide_style, cfg.options)
        like = self.host.contexts["like"]
        label = self.host._like_snapshot(LIKE_DEFAULT, self.host._control_style(like))[-1]
        self.assertEqual(label, "Curtida" if liked else "Não curtida")
        self.assertIn(("Like", label), wide.indicators)
        self.assertEqual(len(self.library.readings), 1)

    def images(self):
        return {p["context"]: p["payload"]["image"] for p in self.output if p["event"] == "setImage"}


class FirstTrack(LikeLab):
    async def test_search_without_playlist_or_inspector(self):
        await self.track("S")
        await self.http.flush()
        # Deixar o agendador identificar a primeira música sem forçar _refresh.
        await until(lambda: self.link.ticket or self.http.responses)
        await self.http.flush()
        self.confirm()
        self.assertFalse(self.host.spotify_inspectors)
        self.assertFalse(self.http.reads)
        self.assertIsNone(self.link())
        self.press()
        await until(lambda: self.http.responses)
        await self.http.flush()
        self.check_display(True)
        self.assertEqual(self.http.reads, [self.uri, self.uri])  # Consulta compartilhada e confirmação.
        self.press()
        await self.http.flush()
        self.check_display(False)
        self.assertEqual(self.http.writes, [("PUT", self.uri), ("DELETE", self.uri)])
        self.assertFalse(self.web.playlists.metadata or self.web.playlists.targets or self.web.api.cache)


class WindowsLike(LikeLab):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.send(event("like", "like", "propertyInspectorDidAppear"))
        await self.http.flush()
        await self.track("A", PLAYLIST)
        await self.resolve()
        self.confirm()
        await self.resolve()
        self.assertEqual(self.http.reads, [self.uri])

    async def test_sources_and_empty_playlist_cache(self):
        cases = (("B", "pesquisa", None), ("C", "álbum", {"uri": "spotify:album:" + "c"*22}),
                 ("D", "rádio", {"uri": "spotify:station:track:" + "a"*22}),
                 ("E", "recomendações", None), ("F", "fila", PLAYLIST), ("G", "sem contexto", None))
        for letter, name, context in cases:
            with self.subTest(source=name):
                await self.track(letter, context)
                if name == "sem contexto":
                    self.http.player.pop("context")
                if name == "fila":
                    self.http.player["item"]["linked_from"] = {"uri": "spotify:track:" + "A"*22}
                await self.resolve()
                self.assertEqual(self.http.reads.count(self.uri), 1)
                self.check_display(False)
                self.press()
                await self.http.flush()
                self.assertEqual(self.http.writes[-1], ("PUT", self.uri))
                self.check_display(True)
        self.assertFalse(self.web.playlists.metadata or self.web.playlists.targets or self.web.api.cache)

    async def test_same_track_outside_playlist_and_external_change(self):
        self.press()
        await self.http.flush()
        self.check_display(True)
        self.http.player["context"] = None
        await self.resolve()
        self.check_display(True)
        self.press()
        await self.http.flush()
        self.check_display(False)
        self.assertEqual(self.http.writes, [("PUT", self.uri), ("DELETE", self.uri)])
        self.http.saved.add(self.uri)
        self.library.readings[self.uri].due = 0
        count = len(self.http.reads)
        previous = self.images()
        self.assertEqual(set(previous), {"like", "wide"})
        self.library.sync()
        await self.http.flush()
        self.check_display(True)
        self.assertTrue(all(self.images()[key] != frame for key, frame in previous.items()))
        self.assertEqual(len(self.http.reads), count+1)
        self.assertEqual(len(self.http.writes), 2)

    async def test_press_during_discovery(self):
        await self.track("B")
        self.press()
        self.press()
        await self.resolve()
        self.assertEqual(self.http.writes, [("PUT", self.uri)])
        self.check_display(True)

    async def test_connect_catches_up_after_both_mismatches(self):
        await self.track("B")
        self.http.player["item"]["name"] = "Outra"
        await self.resolve()
        self.link.timer.cancel()
        self.link._refresh(False)
        await self.http.flush()
        self.assertIn("título", self.link.status()["message"])
        self.assertNotIn("Outra", str(self.link.status()))
        self.assertNotIn(self.uri, self.http.reads)
        self.http.player["item"]["name"] = self.player.props.Title
        self.link.clock = lambda: time.monotonic() + 3
        self.press()
        await self.http.flush()
        self.assertEqual(self.http.writes, [("PUT", self.uri)])
        self.check_display(True)

    async def test_expiry_and_consent_do_not_replay(self):
        await self.track("B")
        self.host.clock = lambda: 1
        self.press()
        self.host.clock = lambda: 5
        await self.resolve()
        self.assertIn("expirou sem envio", self.diagnostic())
        await self.track("C")
        self.press()
        self.send(event("like", "like", "sendToPlugin", command="spotify-connection",
                        operation="revoke-library", accountId="lab", generation=self.web.session.generation))
        self.library.confirm("lab", self.web.session.generation)
        await self.resolve()
        self.assertFalse(self.http.writes)

    async def test_identification_and_availability_are_distinct(self):
        for key, value, detail in (("id", "Z"*22, "URI"), ("is_local", True, "Arquivo local"),
                                   ("is_playable", False, "indisponível"), ("type", "episode", "não é")):
            with self.subTest(field=key):
                await self.track("B")
                self.http.player["item"][key] = value
                await self.resolve()
                self.assertIsNone(self.link())
                self.assertIn(detail, self.link.status()["message"])
                self.assertNotIn(self.uri, str(self.link.status()))
        self.assertNotIn(self.uri, self.http.reads)

    async def test_inspector_reports_scope_and_missing_confirmation(self):
        self.assertIn("Faixa confirmada · Escrita permitida no plugin · Não curtida", self.diagnostic())
        self.assertNotIn("playlist", self.diagnostic())
        self.http.write_error = "insufficient_scope"
        self.press()
        await self.http.flush()
        self.assertEqual(self.host.contexts["like"].library_result, "insufficient_scope")
        self.assertIn("Curtir · HTTP 403 · permissão ausente", self.diagnostic())
        self.http.write_error = ""
        self.http.apply = False
        self.press()
        await self.http.flush()
        self.assertIn("após o envio", self.diagnostic())
        self.assertNotIn(self.uri, self.diagnostic())
        self.assertLessEqual(len(self.diagnostic()), 200)
        self.assertEqual(self.http.writes, [("PUT", self.uri)]*2)
        self.check_display(False)

    async def test_paused_album_with_rounded_desktop_duration(self):
        await self.track("B", {"type": "album", "uri": "spotify:album:" + "b"*22})
        self.player.info.PlaybackStatus = 5
        self.player.time = timeline(position=12, end=199.667, stamp=1)
        self.player.emit("TimelineProperties")
        self.http.player.update(is_playing=False, progress_ms=12000)
        self.http.player["item"]["duration_ms"] = 204666
        await settle()
        await self.resolve()
        self.assertIn("Faixa não confirmada", self.diagnostic())
        self.assertNotIn(self.uri, self.http.reads)
        self.assertIsNotNone(self.link.followup)
        self.press()
        await until(lambda: self.http.responses)
        await self.http.flush()
        self.check_display(True)
        self.assertIn("Curtida · Último envio · Curtir · HTTP 200", self.diagnostic())
        self.press()
        await self.http.flush()
        self.check_display(False)
        self.assertIn("Não curtida · Último envio · Descurtir · HTTP 204", self.diagnostic())
        self.assertNotIn(self.uri, self.diagnostic())
        self.assertEqual(self.http.writes, [("PUT", self.uri), ("DELETE", self.uri)])
        await self.track("C")
        self.assertNotIn("HTTP 204", self.diagnostic())

    async def test_complete_credits_in_order(self):
        await self.track("C", artist="Um; Dois", credits=("Um", "Dois"))
        await self.resolve()
        self.press()
        await self.http.flush()
        self.assertEqual(self.http.writes, [("PUT", self.uri)])
        for letter, artist in (("D", "Dois; Um"), ("E", "Um"), ("F", "Um; Outra")):
            await self.track(letter, artist=artist, credits=("Um", "Dois"))
            await self.resolve()
            self.assertIsNone(self.link())
            self.assertIn("artistas", self.link.status()["message"])

    async def test_switch_before_resolution_and_during_contains(self):
        await self.track("B")
        self.press()
        await self.track("C")
        await self.resolve()
        self.assertFalse(self.http.writes)
        self.press()
        await self.track("D")
        await self.http.flush()
        await self.resolve()
        self.assertFalse(self.http.writes)
        self.check_display(False)

    async def test_switch_before_wire(self):
        self.press()
        for _ in range(3):  # contains, dispositivos e reprodução
            self.http.responses.popleft()()
        self.assertEqual(len(self.http.responses), 1)
        await self.track("G")
        await self.http.flush()
        self.assertFalse(self.http.writes)

    async def test_pending_gsmtc_metadata_at_dispatch(self):
        self.press()
        for _ in range(3):
            self.http.responses.popleft()()
        self.player.props.Title = "Nova"
        self.media._read(self.media._target)
        self.http.responses.popleft()()
        await self.http.flush()
        self.assertFalse(self.http.writes)

    async def test_new_uri_with_identical_metadata_during_verification(self):
        self.press()
        self.http.player["item"].update(id="B"*22, uri="spotify:track:" + "B"*22)
        await self.http.flush()
        self.assertIsNone(self.link())
        self.assertFalse(self.http.writes)
