"""Ambiente UCRT64 descartável. Executar com CPython do desenvolvedor no Windows."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
from zipfile import ZipFile
from xml.sax.saxutils import escape

ROOT = Path(__file__).resolve().parents[1]
BUNDLE = next((ROOT / "plugin").glob("*.sdPlugin"))
LOCK = json.loads(Path(__file__).with_name("windows_packages.json").read_text("utf8"))


# Projeções Python puro. Não carregar extensões para a ABI do CPython MSVC.
WHEELS = {
    "h11-0.16.0": "63cf8bbe7522de3bf65932fda1d9c2772064ffb3dae62d55932da54b31cb6c86",
    "win32more_core-0.8.7": "7420eeb98bcd99a67943c046a24d02accf19a3241571ce691108adc4676ca7d7",
    "win32more_microsoft_windows_sdk_contracts-0.8.10.0.28000.2957":
        "49abca4a17d29d8c5f4cefc37eca62d4af35a0e18e9566901cad05cdf398e2e9",
    "win32more_microsoft_windows_sdk_win32metadata-0.8.71.0.45":
        "bae813841fdd462feec65b76d971720b43b2022c0f806d1e4e228acbe8b3394b",
}


def prepare(base, cache):
    from windows_licenses import record_package
    from windows_tiff import rebuild

    base.mkdir(parents=True, exist_ok=False)
    if not str(base).isascii():
        raise ValueError("Use diretório ASCII para as ferramentas de compilação.")
    fonts = base / "fonts"
    fonts.mkdir()
    pool = base / "pkgs"
    pool.mkdir()
    system = Path(os.environ["SystemRoot"]) / "System32"

    def fetch(item):
        name, sha, url = item
        src = cache / name if cache else None
        if not src or not src.is_file():
            src = pool / name
        if not src.is_file():
            subprocess.run([system / "curl.exe", "--proto", "=https", "--retry", "2",
                            "-fsSL", url, "-o", src], check=True)
        if hashlib.sha256(src.read_bytes()).hexdigest() != sha:
            raise ValueError("SHA-256 incorreto em " + name)
        return src

    packages = [(name, pair[0], "https://repo.msys2.org/mingw/ucrt64/" + name)
                for name, pair in LOCK["msys2"].items()]
    provenance = {"packages": {}, "files": {}}
    with ThreadPoolExecutor(6) as workers:
        for archive in workers.map(fetch, packages):
            record_package(provenance, archive, system / "tar.exe", LOCK["msys2"])
            subprocess.run([system / "tar.exe", "-xf", archive, "--exclude=*.a", "--exclude=*.h",
                            "--exclude=*.pyc", "--exclude=*.mo", "ucrt64/"], cwd=base, check=True)
    rebuild(base, fetch, provenance, LOCK)
    (base / "provenance.json").write_text(json.dumps(provenance), encoding="utf8")
    for package, digest in WHEELS.items():
        name = package + ("-py3-none-any.whl" if package.startswith("h11-") else "-py2.py3-none-any.whl")
        project, version = package.split("-")
        url = f"https://pypi.org/pypi/{project}/{version}/json"
        if cache and (cache / name).is_file():
            wheel = cache / name
        else:
            import urllib.request
            with urllib.request.urlopen(url, timeout=30) as response:
                files = json.load(response)["urls"]
            wheel = fetch((name, digest, next(f["url"] for f in files if f["filename"] == name)))
        if hashlib.sha256(wheel.read_bytes()).hexdigest() != digest:
            raise ValueError("SHA-256 incorreto em " + name)
        with ZipFile(wheel) as archive:
            archive.extractall(base / "deps")
    u = base / "ucrt64"
    for family in ("Sans", "Serif"):
        for suffix in ("", "-Bold"):
            shutil.copy(u / "share/fonts/TTF" / f"DejaVu{family}{suffix}.ttf", fonts)
    shutil.copy(u / "share/licenses/ttf-dejavu/LICENSE", fonts / "DEJAVU.txt")
    for name, sha in LOCK["noto"].items():
        part = "LICENSE" if name == "OFL.txt" else "hinted/ttf/NotoSans/" + name
        url = "https://raw.githubusercontent.com/notofonts/noto-fonts/main/" + part
        shutil.copy(fetch((name, sha, url)), fonts / name)
    (base / "fonts.conf").write_text(
        f"<fontconfig><dir>{escape(fonts.as_posix())}</dir>"
        f"<cachedir>{escape(base.as_posix())}/font-cache</cachedir>"
        "<match><test name='family'><string>Sans</string></test>"
        "<edit name='family' mode='prepend'><string>Noto Sans</string></edit></match></fontconfig>",
        encoding="utf8")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("task", choices=["prepare", "test", "build", "probe", "synthetic",
                                        "read-media", "integrated", "display", "visual-bench", "auth",
                                        "plugin", "plugin-qa", "plugin-smoke", "auth-long", "auth-probe", "auth-probe-long"])
    parser.add_argument("folder", type=Path)
    parser.add_argument("--cache", type=Path)
    args = parser.parse_args()
    base = args.folder.resolve()
    if args.task == "prepare":
        prepare(base, args.cache.resolve() if args.cache else None)
    u = base / "ucrt64"
    python = u / "bin/python.exe"
    system = Path(os.environ["SystemRoot"]) / "System32"
    env = {k: os.environ[k] for k in ("SystemRoot", "WINDIR", "ComSpec", "SystemDrive")}
    env.update(PATH=f"{u / 'bin'};{system}", TEMP=str(base), TMP=str(base), HOME=str(base),
               LOCALAPPDATA=str(base / "local"), APPDATA=str(base / "app"), USERPROFILE=str(base),
               PYTHONNOUSERSITE="1", PYTHONUTF8="1", PYTHONDONTWRITEBYTECODE="1",
               PYTHONPATH=f"{base / 'deps'};{BUNDLE};{ROOT};{ROOT / 'tests'}", PANGOCAIRO_BACKEND="fc",
               FONTCONFIG_FILE=str(base / "fonts.conf"), GI_TYPELIB_PATH=str(u / "lib/girepository-1.0"),
               GDK_PIXBUF_MODULE_FILE=str(u / "lib/gdk-pixbuf-2.0/2.10.0/loaders.cache"),
               GSETTINGS_SCHEMA_DIR=str(u / "share/glib-2.0/schemas"), GSETTINGS_BACKEND="memory",
               GIO_USE_PROXY_RESOLVER="dummy")
    for key in ("cache", "state", "config", "data"):
        env[f"XDG_{key.upper()}_HOME"] = str(base / key)

    def run(*cmd, cwd=base):
        subprocess.run(cmd, cwd=cwd, env=env, check=True,
                       timeout=180 if args.task in ("auth", "auth-long") else None)

    if args.task == "prepare":
        run(u / "bin/gdk-pixbuf-query-loaders.exe", "--update-cache")
        run(u / "bin/glib-compile-schemas.exe", env["GSETTINGS_SCHEMA_DIR"])
    elif args.task == "test":
        run(python, "-m", "unittest", "discover", "-s", "tests", cwd=ROOT)
    elif args.task == "synthetic":
        run(python, ROOT / "scripts/windows_synthetic.py")
    elif args.task == "visual-bench":
        run(python, ROOT / "scripts/windows_visual_bench.py")
    elif args.task in ("display", "auth", "auth-long"):
        import tempfile
        with tempfile.TemporaryDirectory(dir=base) as temp:
            out = Path(temp) / "frames"
            run(python, ROOT / "scripts/windows_frames.py", out, "--integrated" if args.task == "display" else "--" + args.task)
            print((out / "results.json").read_text("utf8"))
    elif args.task == "plugin-smoke":
        run(python, ROOT / "scripts/windows_plugin_smoke.py", base)
    elif args.task in ("plugin", "plugin-qa"):
        from windows_package import build
        build(base, BUNDLE, python, run, args.task == "plugin-qa")
    elif args.task == "build":
        entry = ROOT / "scripts/windows_frames.py"
        run(python, entry, base / "reference")
        (base / "codecs").mkdir()
        run(python, "-c", "from PIL import Image\nim=Image.open('reference/playing.png').convert('RGB')\n"
            "im.save('codecs/test.jpg')\nim.save('codecs/test.webp')")
        flags = ["--add-data", f"{BUNDLE / 'manifest.json'}:."]
        for folder in (BUNDLE / "assets", base / "fonts", base / "codecs"):
            flags.extend(["--add-data", f"{folder}:{folder.name}"])
        for asset in ("inspector.html", "inspector.css", "encoder_editor.js", "inspector.js", "playlist_editor.js",
                      "visual_editor.js", "personal_editor.js"):
            flags.extend(["--add-data", f"{BUNDLE / asset}:."])
        for name in ("Rsvg", "Gdk", "GdkPixbuf", "PangoCairo"):
            flags.extend(["--hidden-import", "gi.repository." + name])
        for name in ("gi.repository.Soup", "tkinter", "PIL", "setuptools"):
            flags.extend(["--exclude-module", name])
        run(python, "-m", "PyInstaller", "--onedir", "--windowed", "--noupx",
            "--name", "GreatSpotifyProbe", "--paths", BUNDLE, *flags,
            "--hidden-import", "gi._gi_cairo", "--distpath", base / "bin", entry)
    else:
        import tempfile
        with tempfile.TemporaryDirectory(dir=base, prefix="Prova São Paulo 音 ") as temp:
            dest = Path(temp)
            app = shutil.copytree(base / "bin/GreatSpotifyProbe", dest / "App local")
            clean = {k: env[k] for k in ("SystemRoot", "WINDIR", "ComSpec", "SystemDrive")}
            clean.update(PATH=str(system), TEMP=temp, TMP=temp, USERPROFILE=temp, APPDATA=temp, LOCALAPPDATA=temp)
            out = dest / "Quadros"
            mode = args.task.replace("auth-probe", "auth")
            options = [] if mode == "probe" else ["--" + mode]
            subprocess.run([app / "GreatSpotifyProbe.exe", out, *options], cwd=dest, check=True, env=clean,
                           timeout=180 if mode == "auth-long" else 90)
            files = list((base / "reference").glob("*.png"))
            if len(files) != 12 or any(p.read_bytes() != (out / p.name).read_bytes() for p in files):
                raise ValueError("Divergência entre o compositor local e o pacote.")
            print((out / "results.json").read_text("utf8"))


if __name__ == "__main__":
    main()
