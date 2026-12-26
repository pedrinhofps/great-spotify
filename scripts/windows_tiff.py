"""Compilar a DLL usada pelo GdkPixbuf sem carregar JBIG-KIT no runtime."""
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import os
from pathlib import Path
import shutil
import subprocess
from zipfile import ZipFile


def rebuild(base, fetch, provenance, lock):
    spec = lock["libtiff"]
    work = base / "tiff"
    work.mkdir()
    prefix = work / "ucrt64"
    system = Path(os.environ["SystemRoot"]) / "System32"
    env = {k: os.environ[k] for k in ("SystemRoot", "WINDIR", "ComSpec", "SystemDrive")}
    env.update(PATH=f"{prefix / 'bin'};{system}", TEMP=str(work), TMP=str(work),
               HOME=str(work), USERPROFILE=str(work), LC_ALL="C")

    def run(*cmd):
        subprocess.run(cmd, cwd=work, env=env, check=True)

    def get(key):
        url = spec[key]
        return fetch((url.rsplit("/", 1)[1], spec["sha256" if key == "source" else key + "_sha256"], url))

    # As versões do compilador ficam isoladas das DLLs distribuídas.
    tools = [(name, digest or lock["msys2"][name][0], "https://repo.msys2.org/mingw/ucrt64/" + name)
             for name, digest in spec["build_packages"].items()]
    with ThreadPoolExecutor(6) as workers:
        for archive in workers.map(fetch, tools):
            run(system / "tar.exe", "-xf", archive, "ucrt64/")
    with ZipFile(get("cmake")) as wheel:
        wheel.extractall(work / "kit")
    run(system / "tar.exe", "-xf", get("source"))
    source = work / "tiff-4.7.2"
    cmake = work / "kit/cmake/data/bin/cmake.exe"
    run(cmake, "-S", source, "-B", "out", "-G", "Ninja", "-DCMAKE_BUILD_TYPE=Release",
        f"-DCMAKE_PREFIX_PATH={prefix.as_posix()}",
        f"-DCMAKE_C_FLAGS=-fno-strict-aliasing -ffile-prefix-map={work.as_posix()}=.",
        "-DCMAKE_SHARED_LINKER_FLAGS=-Wl,--no-insert-timestamp -s",
        "-DBUILD_SHARED_LIBS=ON", "-Djbig=OFF", "-DCMAKE_DISABLE_FIND_PACKAGE_JBIG=ON",
        "-Dtiff-tools=OFF", "-Dtiff-tests=OFF", "-Dtiff-contrib=OFF", "-Dtiff-docs=OFF",
        "-Dtiff-cxx=OFF", "-Dtiff-opengl=OFF", "-Dtiff-install=OFF")
    run(cmake, "--build", "out", "--target", "tiff")
    dll = work / "out/libtiff/libtiff-6.dll"
    data = dll.read_bytes()
    if b"libjbig" in data.lower():
        raise ValueError("libtiff com dependência proibida de JBIG-KIT")
    shutil.copyfile(dll, base / "ucrt64/bin" / dll.name)
    notices = base / "ucrt64/share/licenses/libtiff"
    notices.mkdir()
    shutil.copy(source / "LICENSE.md", notices)
    provenance["files"][sha256(data).hexdigest()] = "libtiff"
    provenance["packages"]["libtiff"] = {
        "version": "4.7.2", "license": "libtiff", "source": spec["source"],
        "source_sha256": spec["sha256"], "recipe": "scripts/windows_tiff.py", "jbig": False,
    }
