
"""Só os formatos de raster admitidos em visual_assets. O SVG passa por Rsvg."""
from pathlib import Path
import subprocess
import sys

from PyInstaller.config import CONF
from PyInstaller.utils.hooks.gi import GiModuleInfo

binaries, datas, hiddenimports = GiModuleInfo("GdkPixbuf", "2.0").collect_typelib_data()
prefix = Path(sys.base_prefix)
source = prefix / "lib/gdk-pixbuf-2.0/2.10.0/loaders"
target = "lib/gdk-pixbuf"
modules = [source / f"libpixbufloader-{kind}.dll" for kind in ("png", "jpeg", "webp")]
binaries.extend((str(file), target + "/loaders") for file in modules)
output = subprocess.check_output([prefix / "bin/gdk-pixbuf-query-loaders.exe", *modules], encoding="utf8")
cache = Path(CONF["workpath"]) / "loaders.cache"
lines = []
for line in output.splitlines():
    if line.startswith("#"):
        continue
    if line.endswith('.dll"'):
        name = line.replace("\\", "/").split("/")[-1]
        line = r'"lib\\gdk-pixbuf\\loaders\\' + name
    lines.append(line)
if sum(line.endswith('.dll"') for line in lines) != len(modules):
    raise ValueError("Módulos de imagem incompletos.")
cache.write_text("\n".join(lines) + "\n", encoding="utf8", newline="\n")
datas.append((str(cache), target))
