"""Prova 8F. Rede exclusivamente em loopback, DPAPI e SMTC descartáveis."""
import asyncio
from collections import Counter
from contextlib import ExitStack
from dataclasses import replace
import json
import os
from pathlib import Path
import secrets
import ssl
from tempfile import TemporaryDirectory
import time
from urllib.parse import parse_qs, urlsplit

from great_spotify.windows_native import apartment

TRACK = "spotify:track:" + "a"*22
LIST = "spotify:playlist:" + "b"*22
COVER = "https://i.scdn.co/image/" + "c"*40
clock = time.perf_counter


def elapsed(start):
    return round(1000*(clock()-start), 3)


def require(ok):
    if not ok:
        raise RuntimeError("Falha na prova autenticada.")


class Server:
    def __init__(self, title, png):
        self.png = png
        self.device = dict(id="lab", name="Estúdio", type="Computer", is_active=True, is_restricted=False,
                           is_private_session=False, volume_percent=20, supports_volume=True)
        item = dict(type="track", id=TRACK[-22:], uri=TRACK, name=title, is_local=False,
                    duration_ms=210000, artists=[dict(name="Estúdio de teste")])
        self.player = dict(device=self.device, item=item, progress_ms=15000, is_playing=False,
                           currently_playing_type="track", context={"uri": LIST}, timestamp=1)
        self.playlist = dict(name="Jardim noturno", uri=LIST, id=LIST[-22:], type="playlist",
                             images=[{"url": COVER}], items={"total": 12})
        self.likes = False
        self.requests = Counter()
        self.access, self.refresh = secrets.token_hex(32), secrets.token_hex(32)
        self.active = self.failures = 0

    def route(self, verb, path, query, body, headers):
        from great_spotify.spotify_credentials import SCOPES
        from great_spotify.spotify_oauth import challenge
        self.requests[verb + " " + ("/image" if path.startswith("/image/") else path)] += 1
        if path == "/api/token":
            fields = parse_qs(body.decode())
            if "code_verifier" in fields:
                require(challenge(fields["code_verifier"][0]) == self.challenge)
            else:
                require(fields["refresh_token"] == [self.refresh])
            return dict(access_token=self.access, refresh_token=self.refresh, token_type="Bearer",
                        scope=" ".join(SCOPES), expires_in=3600)
        if path.startswith("/image/"):
            require("authorization" not in headers)
            return self.png
        require(headers["authorization"] == "Bearer " + self.access)
        if path == "/v1/me":
            return dict(type="user", account_id="lab", display_name="Conta de teste")
        if path == "/v1/me/player/devices":
            return dict(devices=[self.device])
        if path == "/v1/me/player":
            return self.player
        if path == "/v1/me/playlists":
            return dict(items=[self.playlist], next=None, offset=0)
        if path == "/v1/playlists/" + LIST[-22:]:
            return self.playlist
        if path == "/v1/me/library/contains":
            require(query["uris"] == [TRACK])
            return [self.likes]
        if path == "/v1/me/library":
            require(query["uris"] == [TRACK] and verb in ("PUT", "DELETE"))
            self.likes = verb == "PUT"
            return None
        require(verb == "PUT" and query["device_id"] == ["lab"])
        if path == "/v1/me/player/volume":
            self.device["volume_percent"] = int(query["volume_percent"][0])
        elif path == "/v1/me/player/play":
            require(json.loads(body) == {"context_uri": LIST, "offset": {"position": 0}})
            self.player.update(progress_ms=0, is_playing=True, timestamp=2)
        else:
            raise ValueError

    async def serve(self, reader, writer):
        self.active += 1
        try:
            first = await reader.readline()
            if not first:
                return
            verb, url, _ = first.decode().split()
            headers = {}
            while (line := await reader.readline()).strip():
                k, v = line.decode().split(":", 1)
                headers[k.lower()] = v.strip()
            body = await reader.readexactly(int(headers.get("content-length", 0)))
            info = urlsplit(url)
            result = self.route(verb, info.path, parse_qs(info.query), body, headers)
            kind = "image/png" if isinstance(result, bytes) else "application/json"
            data = result if isinstance(result, bytes) else json.dumps(result).encode() if result is not None else b""
            status = 200 if data else 204
            writer.write(f"HTTP/1.1 {status} Test\r\nContent-Type: {kind}\r\n"
                         f"Content-Length: {len(data)}\r\nConnection: close\r\n\r\n".encode() + data)
            await writer.drain()
        except Exception:
            self.failures += 1
        finally:
            writer.close()
            self.active -= 1


async def login(service, server, urls, report):
    from windows_display_lab import until
    from windows_metrics import resources
    from great_spotify.spotify_credentials import SCOPES

    start = clock()
    web = service()
    await until(lambda: not web.session.busy)
    report["empty_ms"] = elapsed(start)
    require(not web.session.tokens)
    report["empty"] = resources()
    ctx = await asyncio.to_thread(ssl.create_default_context)
    require(ctx.check_hostname and ctx.verify_mode == ssl.CERT_REQUIRED)
    report["trust_roots"] = len(ctx.get_ca_certs())
    require(report["trust_roots"] > 0)
    start = clock()
    web.session.connect("0"*32, SCOPES)
    await until(lambda: urls)
    params = parse_qs(urlsplit(urls[0]).query)
    server.challenge = params["code_challenge"][0]
    port = urlsplit(params["redirect_uri"][0]).port
    reader, writer = await asyncio.open_connection("127.0.0.1", port)
    writer.write((f"GET /callback?state={params['state'][0]}&code=fixture HTTP/1.1\r\n"
                  f"Host: 127.0.0.1:{port}\r\n\r\n").encode())
    require(b"200 OK" in await reader.read())
    writer.close()
    await writer.wait_closed()
    await until(lambda: web.session.saved)
    report["oauth_ms"] = elapsed(start)
    await web.aclose()
    start = clock()
    web = service()
    await until(lambda: web.session.saved)
    report["restore_ms"] = elapsed(start)
    report["restored"] = resources()
    web.session.tokens = replace(web.session.tokens, expires_at=1)
    start = clock()
    ready = []
    for _ in range(10):
        web.session.access(SCOPES, lambda token, err: ready.append(bool(token) and not err))
    await until(lambda: len(ready) == 10)
    require(all(ready) and server.requests["POST /api/token"] == 2)
    report["refresh_ms"] = elapsed(start)
    return web


async def exercise(ws, runtime, server, simple, report, long):
    from windows_display_lab import event, placement, dock, until
    from windows_metrics import resources
    from great_spotify.windows_audio import read
    web = runtime.web
    mixer = read(simple)
    frames, status, pages = {}, {}, []

    async def send(message):
        await ws.send(json.dumps(message))

    async def command(operation, **kw):
        await send(event("like", "like", "sendToPlugin", command="spotify-connection",
                         operation=operation, **kw))

    async def click(name):
        for gesture in ("keyDown", "keyUp"):
            await send(event(name, name, gesture))

    async def receive():
        async for line in ws:
            require(server.access not in line and server.refresh not in line)
            packet = json.loads(line)
            data = packet.get("payload", {})
            if packet["event"] == "setImage":
                frames[packet["context"]] = data["image"]
            if "spotifyConnection" in data:
                status.clear()
                status.update(data["spotifyConnection"])
            if "playlistResponse" in data:
                pages.append(data["playlistResponse"])

    require(json.loads(await ws.recv())["event"] == "registerPlugin")
    receiver = asyncio.create_task(receive())
    try:
        await send(dock())
        for i, action in enumerate(runtime.manifest["Actions"], 1):
            name = action["UUID"].split(".")[-1]
            options = {"playlist": dict(playlistUri=LIST), "volumeup": dict(volumeStep=3),
                       "widekey": dict(visual=dict(schemaVersion=1, showLike=True))}.get(name, {})
            await send(placement(name, name, i, **options))
        for name in ("like", "playlist"):
            await send(event(name, name, "propertyInspectorDidAppear"))
        start = clock()
        await command("status")
        await until(lambda: status.get("computer", {}).get("ticket"))
        report["discovery_ms"] = elapsed(start)
        await command("confirm-computer", ticket=status["computer"]["ticket"], generation=status["generation"])
        await command("confirm-library", accountId="lab", generation=status["generation"])
        await until(lambda: web.identity() and web.library.confirmed and len(frames) == 11
                    and runtime.artwork.current(COVER) and web.library.readings.get(TRACK)
                    and web.library.readings[TRACK].state == "off")
        report["lcd"] = len(frames)
        report["all"] = resources()
        await asyncio.sleep(.15)
        require(server.requests["GET /v1/me/library/contains"] == 1)
        initial = frames["widekey"]
        start = clock()
        await send(event("playlist", "playlist", "sendToPlugin", command="spotify-playlists",
                         operation="mine", request=1))
        await until(lambda: pages)
        require(pages[0]["results"][0]["uri"] == LIST)
        report["list_ms"] = elapsed(start)
        start = clock()
        await click("volumeup")
        await until(lambda: runtime.volume.provider("internal").percent == 23)
        require(read(simple) == mixer)
        report["plus3_ms"] = elapsed(start)
        for liked in (True, False):
            start = clock()
            await click("like")
            await until(lambda: server.likes is liked and not web.library.operations
                        and (frames["widekey"] != initial) == liked)
            report["save_ms" if liked else "remove_ms"] = elapsed(start)
        report["cache"] = dict(decoded=runtime.artwork.decoded, hits=runtime.artwork.hits,
                               reused=runtime.artwork.reused)
        if long:
            # O servidor muda fora do plugin. A consulta periódica deve atualizar
            # Curtir e Wide em conjunto, sem uma segunda escrita ou leitor.
            before = server.requests.copy()
            old_like = frames["like"]
            server.likes = True
            start = clock()
            cpu = time.process_time()
            await asyncio.sleep(62)
            report["active_cpu_s"] = round(time.process_time() - cpu, 4)
            report["active_ms"] = elapsed(start)
            report["active"] = resources()
            delta = server.requests - before
            report["active_requests"] = dict(delta)
            require(web.library.readings[TRACK].state == "on" and frames["widekey"] != initial
                    and frames["like"] != old_like and delta["GET /v1/me/library/contains"] == 1
                    and all(path.startswith("GET ") for path in delta))
        start = clock()
        await click("playlist")
        await until(lambda: web.playlists.state and web.playlists.state.position == 0
                    and web.playlists.operation is None)
        report["play_ms"] = elapsed(start)
        require(server.requests["PUT /v1/me/player/play"] == 1)
        await asyncio.sleep(1)
        report["settled"] = resources()
        for name in ("like", "playlist"):
            await send(event(name, name, "propertyInspectorDidDisappear"))
        for name in list(frames):
            await send(event(name, name, "willDisappear"))
        await until(lambda: not web.identity.demand and not runtime.artwork._jobs)
        before = server.requests.copy()
        cpu = time.process_time()
        await asyncio.sleep(62 if long else 1)
        report["idle_cpu_s"] = round(time.process_time() - cpu, 4)
        report["idle"] = resources()
        report["idle_requests"] = sum((server.requests - before).values())
        require(before == server.requests and not web.api.active and not web.api.pending
                and not web.http.tasks and not server.active and not server.failures)
    finally:
        receiver.cancel()
        await asyncio.gather(receiver, return_exceptions=True)


async def measure(root, stack, long):
    from websockets.asyncio.server import serve
    from great_spotify.async_transport import serve_host
    from great_spotify.windows_media import WindowsMedia
    from great_spotify.windows_native import WinRT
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
    from windows_audio_lab import silent

    report = {}
    _, simple = stack.enter_context(silent())
    native = WinRT()
    manager = await native.connect()
    old = list(manager.GetSessions())
    fixture = Fixture(stack)
    png = png_bytes(sample_cover().surface)
    await fixture.publish(png, 210, 15)
    await asyncio.sleep(.9)
    candidates = [s for s in manager.GetSessions()
                  if s.SourceAppUserModelId.casefold() in ("python.exe", "greatspotifyprobe.exe")
                  and all(native.identity(s) != native.identity(p) for p in old)
                  and (await native.metadata(s)).Title == fixture.marker + "1"]
    require(len(candidates) == 1)
    media = WindowsMedia(OnlyFixture(fixture, candidates[0]))
    media.start()
    await until(lambda: media.available and media.state.track.duration_us == 210000000)
    server = Server(fixture.marker + "1", png)
    sock = await asyncio.start_server(server.serve, "127.0.0.1", 0)
    port = sock.sockets[0].getsockname()[1]
    urls = []

    def service():
        http = SpotifyHttp()
        http._open = lambda host: asyncio.open_connection("127.0.0.1", port)
        return WindowsWeb(media, store=WindowsStore(root / "auth"), http=http, hostname="Estúdio",
                          authorize=lambda *a: Authorization(*a, port=0, browser=urls.append))

    web = await login(service, server, urls, report)
    try:
        def reject_mixer():
            raise RuntimeError("Método não selecionado.")

        volume = VolumeMethods(reject_mixer, lambda: ConnectVolume(web.api, media, web.identity, root))
        runtime = WindowsRuntime(media, load_manifest(), None, volume=volume, web=web,
                                 visual=VisualEngine(AssetStore(root / "assets")))
        done = asyncio.get_running_loop().create_future()

        async def host(ws):
            try:
                await exercise(ws, runtime, server, simple, report, long)
                done.set_result(True)
            except Exception as error:
                done.set_exception(error)

        async with serve(host, "127.0.0.1", 0, compression=None) as endpoint:
            await serve_host(endpoint.sockets[0].getsockname()[1], "lab", runtime.session, retries=0)
        await done
        report["requests"] = dict(server.requests)
        web.session.disconnect()
        await until(lambda: not web.session.busy)
        require(not web.store.secret.exists())
        volume.close()
    finally:
        await web.aclose()
        sock.close()
        await sock.wait_closed()
        await media.aclose()
    await asyncio.sleep(.1)
    report["pending"] = len(asyncio.all_tasks()) - 1
    require(report["pending"] == 0)
    return report


def run(long=False):
    with apartment(), ExitStack() as stack, TemporaryDirectory() as temp:
        os.environ["LOCALAPPDATA"] = temp
        return asyncio.run(measure(Path(temp), stack, long))
