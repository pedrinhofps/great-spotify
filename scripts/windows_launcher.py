"""Entrada .py executada pelo Python do Taurilanzi, fora do onedir nativo."""
import os
import sys

# O host inicia na pasta que o próprio importador vai substituir. Não a manter
# aberta nem procurar módulos Python adicionais dentro do pacote.
if __name__ == "__main__":
    source = os.path.dirname(os.path.abspath(__file__))
    sys.path[:] = [p for p in sys.path if p and
                   os.path.normcase(os.path.abspath(p)) != os.path.normcase(source)]
    os.chdir(os.path.dirname(sys.executable))

import hashlib
from pathlib import Path
import re
import shutil
import stat
import subprocess
import time


EXPECTED = ""  # Preenchido pelo empacotador com o SHA-256 da árvore onedir.
EXE = "GreatSpotify.exe"
UUID = "io.github.pedrinhofps.greatspotify"


def regular(path):
    info = path.lstat()
    if getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        raise OSError("Redirecionamento no caminho do runtime.")
    if stat.S_ISDIR(info.st_mode):
        return False
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise OSError("Arquivo de runtime inválido.")
    return True


def files(path):
    if regular(path):
        yield path
    else:
        for item in sorted(path.iterdir(), key=lambda p: p.name):
            yield from files(item)


def digest(root):
    # Delimitação inequívoca: nome UTF-8 terminado por NUL e 32 bytes por conteúdo.
    tree = hashlib.sha256()
    for item in files(root):
        tree.update(item.relative_to(root).as_posix().encode("utf8") + b"\0")
        with item.open("rb") as handle:
            tree.update(hashlib.file_digest(handle, "sha256").digest())
    return tree.hexdigest()


def check_directory(path):
    for entry in (*reversed(path.parents), path):
        if regular(entry):
            raise NotADirectoryError


def discard(folder):
    # Só apagar versões e cópias interrompidas do nosso próprio cache.
    if not re.fullmatch(r"gs-[0-9a-f]{24}(?:\.new)?", folder.name) or regular(folder):
        raise ValueError("Diretório de runtime inválido.")
    # Recusar junções e links em qualquer nível antes da remoção.
    list(files(folder))
    shutil.rmtree(folder)


def prepare(bundle, cache, expected):
    """Com o lock exclusivo. Não publicar cópias parciais nem confiar no cache."""
    if not re.fullmatch("[0-9a-f]{64}", expected):
        raise ValueError("Digest inválido.")
    runtime = cache / ("gs-" + expected[:24])
    if runtime.exists() and digest(runtime) != expected:
        discard(runtime)
    if not runtime.exists():
        staged = runtime.with_suffix(".new")
        if staged.exists():
            discard(staged)
        staged.mkdir(mode=0o700)
        check_directory(bundle)
        for part in (EXE, "_internal"):
            for item in files(bundle / part):
                target = staged / item.relative_to(bundle)
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(item, target)
        if digest(staged) != expected:
            raise ValueError("Runtime incompleto ou alterado.")
        staged.rename(runtime)
    for old in cache.glob("gs-*"):
        if old != runtime:
            try:
                discard(old)
            except (ValueError, OSError):
                # Versão ainda em liberação, tentar novamente na próxima partida.
                pass
    return runtime


def bind_lifetime():
    """Incluir o supervisor antes do spawn, para o filho já nascer no job."""
    import ctypes as c
    from ctypes import wintypes as w

    class BasicLimits(c.Structure):
        _fields_ = [("process_time", c.c_int64), ("job_time", c.c_int64),
                    ("flags", w.DWORD), ("minimum", c.c_size_t), ("maximum", c.c_size_t),
                    ("active", w.DWORD), ("affinity", c.c_size_t),
                    ("priority", w.DWORD), ("scheduling", w.DWORD)]

    class Limits(c.Structure):
        _fields_ = [("basic", BasicLimits), ("io", c.c_uint64 * 6),
                    ("memory", c.c_size_t * 4)]

    kernel = c.WinDLL("kernel32", use_last_error=True)
    create = kernel.CreateJobObjectW
    create.argtypes, create.restype = [c.c_void_p, w.LPCWSTR], w.HANDLE
    configure = kernel.SetInformationJobObject
    configure.argtypes = [w.HANDLE, c.c_int, c.c_void_p, w.DWORD]
    assign = kernel.AssignProcessToJobObject
    assign.argtypes = [w.HANDLE, w.HANDLE]
    limits = Limits()
    limits.basic.flags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    job = create(None, None)
    # JobObjectExtendedLimitInformation = 9. O pseudo-handle -1 é o processo
    # atual. Só ele possui o handle do job. O Windows o fecha ao sair, inclusive
    # se o host chamar TerminateProcess durante uma atualização ou reinício.
    if not job or not configure(job, 9, c.byref(limits), c.sizeof(limits)) or not assign(job, -1):
        raise c.WinError(c.get_last_error())


def acquire(lease):
    import msvcrt

    # Em trocas rápidas o Windows pode ainda estar liberando o handle anterior.
    # Um segundo supervisor ativo nunca entra no cache em paralelo.
    for attempt in range(11):
        try:
            msvcrt.locking(lease.fileno(), msvcrt.LK_NBLCK, 1)
            return
        except PermissionError:
            if attempt == 10:
                raise
            time.sleep(.05)


def main(bundle, args):
    if (sys.platform != "win32" or len(args) not in (6, 8) or
            args[::2] != ["-port", "-pluginUUID", "-registerEvent", "-info"][:len(args)//2] or
            not re.fullmatch("[0-9]{1,5}", args[1]) or not 0 < int(args[1]) < 65536 or
            args[3] != UUID or args[5] != "registerPlugin"):
        return 2
    local = Path(os.environ.get("LOCALAPPDATA", ""))
    if not local.is_absolute() or not re.fullmatch("[a-zA-Z]:", local.drive) or ".." in local.parts:
        raise OSError("LocalAppData indisponível.")
    check_directory(local)
    cache = local / "Great Spotify" / "runtime"
    for folder in (cache.parent, cache):
        folder.mkdir(mode=0o700, exist_ok=True)
        check_directory(folder)
    bind_lifetime()
    lock = cache / "launcher.lock"
    try:
        regular(lock)
        mode = "r+b"
    except FileNotFoundError:
        mode = "x+b"
    with lock.open(mode) as lease:
        acquire(lease)
        runtime = prepare(bundle, cache, EXPECTED)
        env = {k: v for k, v in os.environ.items() if not k.upper().startswith(("PYTHON", "_PYI_"))}
        env["PATH"] = str(Path(os.environ["SystemRoot"]) / "System32")
        return subprocess.run([runtime / EXE, *args], cwd=runtime, env=env,
                              creationflags=subprocess.CREATE_NO_WINDOW).returncode


if __name__ == "__main__":
    try:
        sys.exit(main(Path(source), sys.argv[1:]))
    except Exception as error:
        # O host guarda stderr. Não registrar nomes de arquivo, -info ou dados de conta.
        if sys.stderr is not None:
            print("Great Spotify:", type(error).__name__, file=sys.stderr)
        sys.exit(1)
