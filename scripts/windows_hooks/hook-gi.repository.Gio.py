"""Gio local. A Web API usa ssl do Python, sem os módulos de proxy e GnuTLS."""
from pathlib import Path
import sys

from PyInstaller.utils.hooks.gi import GiModuleInfo

gio = GiModuleInfo("Gio", "2.0")
binaries, datas, hiddenimports = gio.collect_typelib_data()
hiddenimports.append("gi.repository.GioWin32")
openssl = Path(sys.base_prefix) / "lib/gio/modules/libgioopenssl.dll"
binaries.append((str(openssl), "gio_modules"))
