"""Entrada exclusiva da prova integrada. Nunca carregar em um perfil normal."""
import asyncio
import base64
from contextlib import ExitStack, asynccontextmanager
import hashlib
import json
import os
from pathlib import Path
import struct
import sys
import tempfile
import time

from windows_plugin import main
from great_spotify.windows_native import apartment, WinRT


def log(event, **fields):
    with (root / "qa.jsonl").open("a", encoding="utf8") as out:
        print(json.dumps(dict(at=time.time(), pid=os.getpid(), event=event, **fields)), file=out)


def trace(packet):
    data = packet.get("payload", {})
    name = packet.get("event")
    fields = {k: packet[k] for k in ("action", "context", "device") if k in packet}
    for k in ("coordinates", "controller", "ticks", "pressed", "width", "height"):
        if k in data:
            fields[k] = data[k]
    if name == "setImage":
        raw = base64.b64decode(data["image"].split(",")[1])
        fields.update(size=struct.unpack(">II", raw[16:24]), sha=hashlib.sha256(raw).hexdigest())
    log(name, **fields)


@asynccontextmanager
async def fixture():
    with apartment(), ExitStack() as stack:
        from great_spotify.windows_media import WindowsMedia
        from great_spotify.windows_runtime import WindowsRuntime
        from great_spotify.windows_methods import VolumeMethods
        from great_spotify.windows_connect import ConnectVolume
        from great_spotify.windows_web import WindowsWeb
        from great_spotify.windows_http import SpotifyHttp
        from great_spotify.windows_oauth import Authorization
        from great_spotify.windows_vault import WindowsStore
        from great_spotify.runtime import load_manifest
        from great_spotify.render import VisualEngine
        from great_spotify.now_playing import sample_cover
        from great_spotify.visual_assets import AssetStore, png_bytes
        from windows_display_lab import until
        from windows_synthetic import Fixture, OnlyFixture
        from windows_auth_lab import login, Server

        class Api(Server):
            def route(self, verb, path, query, body, headers):
                result = super().route(verb, path, query, body, headers)
                log("http", route=verb+" "+path.split("?")[0][:26], volume=self.device["volume_percent"])
                return result

        class Player(Fixture):
            def update(self, key, value):
                super().update(key, value)
                log("smtc", key=key, index=self.index)

        class Host(WindowsRuntime):
            def session(self, send):
                def observed(packet):
                    trace(packet)
                    return send(packet)
                session = super().session(observed)
                receive = session.receive

                def incoming(raw):
                    trace(json.loads(raw))
                    receive(raw)
                    log("contexts", count=len(session.contexts))
                session.receive = incoming
                return session

        temp = Path(stack.enter_context(tempfile.TemporaryDirectory(dir=root)))
        native = WinRT()
        manager = await native.connect()
        old = list(manager.GetSessions())
        player = Player(stack)
        png = png_bytes(sample_cover().surface)
        await player.publish(png, 210, 15)
        await asyncio.sleep(.9)
        found = [s for s in manager.GetSessions()
                 if s.SourceAppUserModelId.casefold() == "greatspotifyqa.exe"
                 and all(native.identity(s) != native.identity(p) for p in old)
                 and (await native.metadata(s)).Title == player.marker+"1"]
        if len(found) != 1:
            raise RuntimeError("Produtor de teste ausente ou ambíguo.")
        media = WindowsMedia(OnlyFixture(player, found[0]))
        media.start()
        await until(lambda: media.available)
        server = Api(player.marker+"1", png)
        sock = await asyncio.start_server(server.serve, "127.0.0.1", 0)
        urls = []

        def service():
            http = SpotifyHttp()
            http._open = lambda host: asyncio.open_connection("127.0.0.1", sock.sockets[0].getsockname()[1])
            return WindowsWeb(media, store=WindowsStore(temp/"auth"), http=http, hostname="Estúdio",
                              authorize=lambda *a: Authorization(*a, port=0, browser=urls.append))

        web = await login(service, server, urls, {})
        volume = VolumeMethods(None, lambda: ConnectVolume(web.api, media, web.identity, temp))
        try:
            yield Host(media, load_manifest(), None, volume=volume, web=web,
                       visual=VisualEngine(AssetStore.local()))
        finally:
            volume.close()
            await web.aclose()
            sock.close()
            await sock.wait_closed()
            await media.aclose()
            log("closed", failures=server.failures)


if __name__ == "__main__":
    root = Path(os.environ["TAURILANZI_DATA_DIR"]).resolve()
    if (not os.environ.get("TAURILANZI_NO_DOCK") or not (root/"8g1.lab").is_file()
            or Path(os.environ["LOCALAPPDATA"]).resolve() != root / "local"):
        sys.exit(2)
    log("entry")
    sys.exit(main(fixture))
