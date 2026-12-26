
"""Inventário do onedir. A proveniência vem dos arquivos MSYS2 fixados no lock."""
import gzip
from hashlib import sha256
import json
from pathlib import Path
import subprocess


def record_package(index, archive, tar, lock):
    """Ler apenas metadados do pacote já conferido pelo preparador."""
    def read(member):
        return subprocess.check_output([tar, "-xOf", archive, member])

    meta = dict(line.split(" = ", 1) for line in read(".PKGINFO").decode().splitlines() if " = " in line)
    name = meta["pkgname"].removeprefix("mingw-w64-ucrt-x86_64-")
    version = meta["pkgver"]
    checksum, license_id = lock[archive.name]
    index["packages"][name] = {
        "version": version, "license": license_id,
        "binary": archive.name, "sha256": checksum,
        "source": f"https://repo.msys2.org/mingw/sources/{meta['pkgbase']}-{version}.src.tar.zst",
    }
    for entry in gzip.decompress(read(".MTREE")).decode().splitlines():
        if "sha256digest=" not in entry:
            continue
        path = entry.split(" ", 1)[0]
        if path.lower().endswith((".pyd", ".dll", ".ttf", ".typelib", ".exe")):
            digest = entry.split("sha256digest=")[1].split()[0]
            index["files"][digest] = name


def add_notices(z, bundle, base, app):
    index = json.loads((base / "provenance.json").read_text("utf8"))
    licenses = base / "ucrt64/share/licenses"
    extra = Path(__file__).with_name("windows_notices")
    root = bundle.name + "/licenses/"
    used = {"python", "pyinstaller", "python-websockets", "python-gobject", "python-cairo"}
    files = {}
    noto = json.loads(Path(__file__).with_name("windows_packages.json").read_text("utf8"))["noto"]
    for path in sorted(app.rglob("*")):
        if path.suffix.lower() not in (".pyd", ".dll", ".ttf", ".typelib", ".exe"):
            continue
        digest = sha256(path.read_bytes()).hexdigest()
        if path.parent == app and path.suffix == ".exe":
            owner = "Great Spotify + PyInstaller"
        elif noto.get(path.name) == digest:
            owner = "Noto Sans"
        else:
            owner = index["files"][digest]  # Recusar binário sem origem conhecida.
            used.add(owner)
        files[path.relative_to(app).as_posix()] = {"package": owner, "sha256": digest}
    packages = {}
    for name in sorted(used):
        record = packages[name] = index["packages"][name]
        if name == "jbigkit" and record["version"] == "2.2-1":
            # Preservar o rótulo do pacote e distinguir a licença dos fontes da DLL.
            record["library_license"] = "GPL-2.0-or-later"
            record["source_sha256"] = "e178cb1bc49ff50d9a8d4040b61f9a4784baf0b25618e8a3a03c09b83f42c0cb"
        folder = licenses / ("python3.14" if name == "python" else name)
        texts = sorted(path for path in folder.rglob("*") if path.is_file())
        if not texts:
            texts = [extra / (name + ".txt")]
        for path in texts:
            z.write(path, root + "ucrt64/" + name + "/" + path.relative_to(
                folder if path.is_relative_to(folder) else extra).as_posix())
    z.write(extra / "COPYING.LGPL", root + "ucrt64/gobject-introspection-runtime/COPYING.LGPL")
    z.write(extra / "win32more.txt", root + "win32more.txt")
    z.write(base / "deps/h11-0.16.0.dist-info/licenses/LICENSE.txt", root + "h11.txt")
    for info in sorted((base / "deps").glob("*.dist-info")):
        name, version = info.name.removesuffix(".dist-info").rsplit("-", 1)
        packages[name] = {"version": version, "license": "MIT",
                          "source": f"https://pypi.org/project/{name}/{version}/"}
    packages["Noto Sans"] = {"license": "OFL-1.1", "sha256_by_file": noto,
                             "source": "https://github.com/notofonts/noto-fonts"}
    inventory = {"components": packages, "runtime": files,
                 "python": {"stdlib": "python", "gi": "python-gobject", "cairo": "python-cairo",
                            "websockets": "python-websockets", "h11": "h11", "win32more": "win32more_*",
                            "great_spotify": "Great Spotify", "bootloader and runtime hooks": "pyinstaller"}}
    z.writestr(root + "components.json", json.dumps(inventory, indent=2, sort_keys=True) + "\n")
    original = (bundle / "THIRD_PARTY_NOTICES.md").read_text("utf8")
    z.writestr(bundle.name + "/THIRD_PARTY_NOTICES.md", """# Great Spotify for Windows x64

See LICENSE for Great Spotify and MPRIS Now Playing. Each bundled dependency
retains its own license. See licenses/components.json for the actual binary
inventory, source links, package versions and hashes, licenses/ for the notices
and _internal/fonts/ for font licenses. The win32more projections use the MIT
license (https://github.com/ynkdir/py-win32more). The host provides its own
Python for launch.py. GreatSpotify.exe embeds a separate Python runtime.

GdkPixbuf loads libtiff, which depends on libjbig. JBIG-KIT 2.2
Copyright 1995-2026 Markus Kuhn (https://www.cl.cam.ac.uk/~mgk25/jbigkit/).
The headers of libjbig/jbig.c and libjbig/jbig_ar.c allow GPL version 2
or later. See licenses/ucrt64/jbigkit/COPYING and the MSYS2 source archive
in licenses/components.json for the upstream sources, build recipe and patch.
The MIT license for Great Spotify does not cover these libraries.

Dynamic libraries may be replaced. To rebuild with modified libraries, place
GreatSpotify.exe and _internal/ alone in a directory, replace the libraries,
then run the following from the matching source checkout's scripts/ folder
with Python 3.11 or later. Use absolute paths and a separate working copy.
This regenerates the integrity check without a signing key.

    from pathlib import Path
    from windows_package import launcher
    app = Path("C:/work/modified-runtime")
    Path("C:/work/launch.py").write_text(launcher(app), encoding="utf8")

Use the new launch.py alongside those two entries in the plugin, keeping the
outer manifest, inspector, assets and notices. The next start prepares a new
cache. Modification and reverse engineering for debugging modifications of
the LGPL components are permitted. The following dependency table describes
the separate Linux build.

""" + original)
