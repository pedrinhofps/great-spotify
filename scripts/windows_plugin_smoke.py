"""Exercita o ZIP Windows com perfil descartável, descoberta nativa e sem comandos."""
import asyncio
import base64
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import struct
import sys
from tempfile import TemporaryDirectory
from zipfile import ZipFile

import pefile
from websockets.asyncio.server import serve

from great_spotify.windows_native import apartment

UUID = "io.github.pedrinhofps.greatspotify"
DEVICE = "00000000-0000-4000-8000-00000000d200"


def verify_package(directory, root):
    """Validar versão e estrutura sem iniciar o host, o plugin ou a descoberta."""
    path, = directory.glob("*.zip")
    digest = sha256(path.read_bytes()).hexdigest()
    if digest != path.with_suffix(".zip.sha256").read_text("ascii").split()[0]:
        raise ValueError("Checksum incorreto.")
    with ZipFile(path) as archive:
        assert not any("gnutls" in name.lower() and name.endswith(".dll") for name in archive.namelist())
        if archive.testzip() or any(not name.startswith(UUID+".sdPlugin/") or ".." in Path(name).parts
                                    for name in archive.namelist()):
            raise ValueError("Pacote inválido.")
        archive.extractall(root)
    bundle = root / (UUID+".sdPlugin")
    manifest = json.loads((bundle/"manifest.json").read_text("utf8"))
    source = Path(__file__).resolve().parents[1] / "plugin" / bundle.name / "manifest.json"
    version = json.loads(source.read_text("utf8"))["Version"]
    assert manifest["Version"] == version and path.name == f"Great-Spotify-{version}-Windows-x64.zip"
    assert manifest["CodePathWin"] == "launch.py" and manifest["UUID"] == UUID
    assert "MPRIS" not in json.dumps(manifest)
    assert (bundle/"manifest.json").read_bytes() == (bundle/"_internal/manifest.json").read_bytes()
    inventory = json.loads((bundle / "licenses/components.json").read_text("utf8"))
    assert "jbigkit" not in inventory["components"]
    assert inventory["components"]["libtiff"]["jbig"] is False
    assert (bundle / "licenses/ucrt64/librsvg/rust.txt").is_file()
    assert all(path.relative_to(bundle).as_posix() in inventory["runtime"]
               for path in bundle.rglob("*") if path.suffix.lower() in (".exe", ".dll", ".pyd"))
    for relative, record in inventory["runtime"].items():
        path = bundle / relative
        assert sha256(path.read_bytes()).hexdigest() == record["sha256"]
        if path.suffix.lower() in (".exe", ".dll", ".pyd"):
            with pefile.PE(str(path), fast_load=True) as module:
                assert module.FILE_HEADER.Machine == 0x8664
                module.parse_data_directories(directories=[
                    pefile.DIRECTORY_ENTRY["IMAGE_DIRECTORY_ENTRY_IMPORT"],
                    pefile.DIRECTORY_ENTRY["IMAGE_DIRECTORY_ENTRY_DELAY_IMPORT"],
                ])
                for table in ("DIRECTORY_ENTRY_IMPORT", "DIRECTORY_ENTRY_DELAY_IMPORT"):
                    assert not any(b"libjbig" in entry.dll.lower() for entry in getattr(module, table, ()))
    exe = bundle / "GreatSpotify.exe"
    binary = exe.read_bytes()
    pe, = struct.unpack_from("<I", binary, 60)
    assert binary[pe:pe+6] == b"PE\x00\x00\x64\x86" and struct.unpack_from("<H", binary, pe+92) == (2,)
    with pefile.PE(data=binary) as image:
        fixed = image.VS_FIXEDFILEINFO[0]
        major, minor, patch = map(int, version.split("."))
        assert fixed.FileVersionMS == fixed.ProductVersionMS == (major << 16 | minor)
        assert fixed.FileVersionLS == fixed.ProductVersionLS == (patch << 16)
        strings = next(item for group in image.FileInfo for item in group if item.Key == b"StringFileInfo")
        fields = strings.StringTable[0].entries
        assert fields[b"FileVersion"] == fields[b"ProductVersion"] == version.encode()
        assert fields[b"OriginalFilename"] == exe.name.encode() and fields[b"ProductName"] == b"Great Spotify"
    expected = {a["UUID"].split(".")[-1] for a in manifest["Actions"]}
    assert len(expected) == 12
    assert sum(a.get("VisibleInActionsList", True) for a in manifest["Actions"]) == 11
    assert manifest["Actions"][-1]["VisibleInActionsList"] is False
    expected.remove("encoder")
    assert manifest["Actions"][-1]["Controllers"] == ["Encoder"]
    assert (bundle/"catalog/encoder.svg").is_file()
    return bundle, manifest, expected, digest


async def exercise(directory, root):
    from windows_display_lab import dock, event, placement

    bundle, manifest, expected, digest = verify_package(directory, root)
    rounds = []

    async def host(ws):
        assert json.loads(await ws.recv()) == dict(event="registerPlugin", uuid=UUID)
        if not rounds:
            # Reproduzir a ordem do importador no diretório temporário: apagar
            # o pacote antes de parar o processo. O runtime deve seguir ativo.
            assert bundle.resolve() == root.resolve() / (UUID + ".sdPlugin")
            shutil.rmtree(bundle)
        images = {}
        for i, name in enumerate(sorted(expected), 1):
            await ws.send(json.dumps(placement(name, name, i, DEVICE)))
        await ws.send(json.dumps(placement("next", "origin", 0, DEVICE)))
        dial = placement("mute", "dial", 1, DEVICE)
        dial["payload"]["controller"] = "Encoder"
        await ws.send(json.dumps(dial))
        await ws.send(json.dumps(dock(DEVICE, "Minha mesa")))
        # Simular a abertura do WebView antes de o host anunciar o inspector.
        # O perfil descartável nunca autoriza uma conta ou um comando.
        await ws.send(json.dumps(event("playlist", "playlist", "sendToPlugin", device=DEVICE,
                                       command="spotify-connection", operation="status")))
        for name in ("playlist", "volumedown"):
            await ws.send(json.dumps(event(name, name, "propertyInspectorDidAppear", device=DEVICE)))
        account_ready = volume_ready = False
        while set(images) != expected or not (account_ready and volume_ready):
            packet = json.loads(await asyncio.wait_for(ws.recv(), 5))
            if packet["event"] == "sendToPropertyInspector":
                payload = packet["payload"]
                if status := payload.get("spotifyConnection"):
                    assert packet["context"] == "playlist"
                    assert not status["connected"] and not status["scopes"] and not status["clientId"]
                    assert status["redirectUri"] == "http://127.0.0.1:8765/callback"
                    account_ready = status["state"] == "disconnected" and status["diagnostic"] == ""
                if "localVolume" in payload:
                    assert packet["context"] == "volumedown"
                    volume_ready = bool(payload["localVolume"])
                continue
            assert packet["event"] == "setImage" and packet["context"] in expected
            name = packet["context"]
            png = base64.b64decode(packet["payload"]["image"].split(",")[1], validate=True)
            assert struct.unpack(">II", png[16:24]) == (452 if name == "widekey" else 196, 196)
            images[name] = sha256(png).hexdigest()
        rounds.append(images)
        await ws.close(code=1011 if len(rounds) == 1 else 1000)

    env = {k: os.environ[k] for k in ("SystemRoot", "WINDIR", "ComSpec", "SystemDrive")}
    env.update(PATH=str(Path(env["SystemRoot"])/"System32"), TEMP=str(root), TMP=str(root),
               APPDATA=str(root), LOCALAPPDATA=str(root), USERPROFILE=str(root))
    async with serve(host, "127.0.0.1", 0, compression=None) as server:
        process = await asyncio.create_subprocess_exec(
            sys.executable, bundle / manifest["CodePathWin"],
            "-port", str(server.sockets[0].getsockname()[1]), "-pluginUUID", UUID,
            "-registerEvent", "registerPlugin", "-info", "{}", cwd=bundle, env=env)
        try:
            result = await asyncio.wait_for(process.wait(), 20)
        finally:
            if process.returncode is None:
                process.kill()
                await process.wait()
    # A reprodução local pode mudar entre os registros.
    assert result == 0 and len(rounds) == 2 and rounds[0].keys() == rounds[1].keys()
    print("Pacote liberado, 11 PNGs por registro, conta e volume, reconexão e saída normal. SHA-256", digest)


if __name__ == "__main__":
    base = Path(sys.argv[1])
    with apartment(), TemporaryDirectory(prefix="Plugin São Paulo 音 ", dir=base) as folder:
        asyncio.run(exercise(base / "GreatSpotify", Path(folder)))
