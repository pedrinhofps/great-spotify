"""Build de desenvolvimento. Uma pasta sdPlugin e nenhum runtime externo."""
import hashlib
import json
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

from package import PACKAGE_FILES


def build(base, bundle, python, run, qa):
    scripts = Path(__file__).resolve().parent
    name = "GreatSpotifyQA" if qa else "GreatSpotify"
    version = "1.1.0-dev.8g2r.1" if qa else "1.1.0-preview.2"
    dest = base / name
    dest.mkdir()
    manifest = json.loads((bundle / "manifest.json").read_text("utf8"))
    manifest.pop("CodePathLin")
    manifest.update(Version=version, OS=[{"Platform": "windows"}],
                    CodePathWin=name+".exe", CodePath=name+".exe",
                    Description="Great Spotify 1.1.0 Windows Preview 2 · Spotify e mídia local na Wide Key.")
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
        "--additional-hooks-dir", scripts / "windows_hooks",
        "--name", name, "--paths", bundle, *flags, "--distpath", dest, entry, cwd=dest)
    app = dest / name
    archive = dest / f"Great-Spotify-{version}-Windows-x64.zip"
    with ZipFile(archive, "x", ZIP_DEFLATED) as z:
        def add(file, relative):
            z.write(file, bundle.name + "/" + relative)
        add(data, "manifest.json")
        licenses = base / "ucrt64/share/licenses"
        for file in sorted(licenses.rglob("*")):
            if file.is_file():
                add(file, "licenses/ucrt64/" + file.relative_to(licenses).as_posix())
        add(base / "deps/h11-0.16.0.dist-info/licenses/LICENSE.txt", "licenses/h11.txt")
        for info in sorted((base / "deps").glob("win32more*.dist-info/METADATA")):
            add(info, "licenses/" + info.parent.stem + ".txt")
        add(bundle / "catalog/encoder.svg", "catalog/encoder.svg")
        for item in PACKAGE_FILES:
            if item == "THIRD_PARTY_NOTICES.md":
                original = (bundle / item).read_text("utf8")
                z.writestr(bundle.name + "/" + item,
                           "# Windows x64\n\nThis personal build bundles Python, win32more, h11, "
                           "native libraries and fonts. See licenses/ for notices from the build environment "
                           "(a superset of the runtime), and _internal/fonts/ for font licenses. "
                           "The packaging description below applies to Linux.\n\n" + original)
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
