"""Uma pasta sdPlugin com entrada do Taurilanzi e runtime Windows x64."""
import hashlib
import json
from pathlib import Path
import re
from zipfile import ZIP_DEFLATED, ZipFile

from package import PACKAGE_FILES
from windows_launcher import digest as runtime_digest


def launcher(app):
    """Gerar novamente após substituir bibliotecas por versões modificadas."""
    template = Path(__file__).with_name("windows_launcher.py").read_text("utf8")
    return template.replace('EXPECTED = ""', f'EXPECTED = "{runtime_digest(app)}"', 1)


def version_resource(version, name):
    """Gerar VERSIONINFO a partir da mesma versão usada pelo host e pelo ZIP."""
    if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+(?:-qa)?", version):
        raise ValueError("Versão Windows inválida.")
    numbers = tuple(map(int, version.removesuffix("-qa").split("."))) + (0,)
    if max(numbers) > 65535:
        raise ValueError("Versão fora dos limites do PE.")
    fields = {
        "ProductName": "Great Spotify",
        "FileDescription": "Great Spotify — Windows Edition",
        "FileVersion": version, "ProductVersion": version,
        "InternalName": name, "OriginalFilename": name + ".exe",
    }
    strings = ",\n".join(f"StringStruct({k!r}, {v!r})" for k, v in fields.items())
    return f"""VSVersionInfo(
    ffi=FixedFileInfo(filevers={numbers}, prodvers={numbers}),
    kids=[StringFileInfo([StringTable('041604B0', [{strings}])]),
          VarFileInfo([VarStruct('Translation', [1046, 1200])])])
"""


def build(base, bundle, python, run, qa):
    scripts = Path(__file__).resolve().parent
    name = "GreatSpotifyQA" if qa else "GreatSpotify"
    dest = base / name
    dest.mkdir()
    manifest = json.loads((bundle / "manifest.json").read_text("utf8"))
    version = manifest["Version"] + ("-qa" if qa else "")
    manifest.pop("CodePathLin")
    # Em outros sistemas o fallback PE é recusado pelo importador. No Windows
    # o CodePathWin tem precedência e usa o Python embutido no Taurilanzi.
    manifest.update(Version=version, OS=[{"Platform": "windows"}],
                    CodePathWin=name+".exe" if qa else "launch.py", CodePath=name+".exe",
                    Description="Controles locais do Spotify e mídia do Windows na Wide Key.")
    import sys
    sys.path.insert(0, str(bundle))
    from great_spotify.encoders import experimental_manifest
    manifest = experimental_manifest(manifest)
    for action in manifest["Actions"]:
        if action["UUID"].endswith((".volumeup", ".volumedown", ".mute")):
            action["Tooltip"] = "Teste local da barra de volume. Use apenas com a reprodução neste computador."
        if action["UUID"].endswith(".widekey"):
            action["Tooltip"] = "Exibe a mídia do player selecionado no Windows."
    data = dest / "manifest.json"
    data.write_text(json.dumps(manifest, indent=2, ensure_ascii=False)+"\n", encoding="utf8", newline="\n")
    resource = dest / "version.txt"
    resource.write_text(version_resource(version, name), encoding="utf8", newline="\n")
    flags = []
    for src, target in ((bundle/"assets", "assets"), (base/"fonts", "fonts"), (data, ".")):
        flags.extend(["--add-data", f"{src}:{target}"])
    for mod in ("gi.repository.Rsvg", "gi.repository.Gdk", "gi.repository.GdkPixbuf",
                "gi.repository.PangoCairo", "gi._gi_cairo"):
        flags.extend(["--hidden-import", mod])
    for mod in ("gi.repository.Soup", "tkinter", "PIL", "setuptools"):
        flags.extend(["--exclude-module", mod])
    entry = scripts / ("windows_host_qa.py" if qa else "windows_plugin.py")
    run(python, "-m", "PyInstaller", "--onedir", "--windowed", "--noupx",
        "--version-file", resource,
        "--additional-hooks-dir", scripts / "windows_hooks",
        "--name", name, "--paths", bundle, *flags, "--distpath", dest, entry, cwd=dest)
    write_archive(base, bundle, dest / name, data, dest, version, qa)


def write_archive(base, bundle, app, data, dest, version, qa):
    """Empacotar o onedir compilado e os avisos sem alterar os binários."""
    from windows_licenses import add_notices

    archive = dest / f"Great-Spotify-{version}-Windows-x64.zip"
    with ZipFile(archive, "x", ZIP_DEFLATED, compresslevel=9) as z:
        def add(file, relative):
            z.write(file, bundle.name + "/" + relative)
        add(data, "manifest.json")
        if not qa:
            z.writestr(bundle.name + "/launch.py", launcher(app))
        add_notices(z, bundle, base, app)
        add(bundle / "catalog/encoder.svg", "catalog/encoder.svg")
        for item in PACKAGE_FILES:
            if item == "THIRD_PARTY_NOTICES.md":
                continue
            if not item.startswith(("great_spotify/", "assets/")) and item not in ("run-plugin", "manifest.json"):
                add(bundle / item, item)
        for file in sorted(app.rglob("*")):
            if file.is_file():
                add(file, file.relative_to(app).as_posix())
    with ZipFile(archive) as z:
        if z.testzip() or len(z.namelist()) != len(set(z.namelist())):
            raise ValueError("ZIP inválido.")
    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    archive.with_suffix(".zip.sha256").write_text(f"{digest}  {archive.name}\n", encoding="ascii", newline="\n")
    print(archive, digest)
