"""DPAPI do usuário. Uma sessão por diretório mantém o lock até drenar o executor."""
import asyncio
from contextlib import ExitStack
import ctypes as c
from ctypes import wintypes as w

from . import storage
from .spotify_credentials import ConnectionFile


class Blob(c.Structure):
    _fields_ = [("size", w.DWORD), ("data", c.c_void_p)]


MAGIC = b"GS-DPAPI\x01"
CRYPTPROTECT_UI_FORBIDDEN = 1
crypt = c.WinDLL("crypt32", use_last_error=True)
security = c.WinDLL("advapi32", use_last_error=True)
free = c.WinDLL("kernel32").LocalFree
free.argtypes, free.restype = [c.c_void_p], c.c_void_p
for function in (crypt.CryptProtectData, crypt.CryptUnprotectData):
    function.argtypes = [c.POINTER(Blob), c.c_void_p, c.POINTER(Blob), c.c_void_p,
                         c.c_void_p, w.DWORD, c.POINTER(Blob)]
    function.restype = w.BOOL


def protect(data, *, decrypt=False):
    buffer = c.create_string_buffer(data)
    source = Blob(len(data), c.addressof(buffer))
    result = Blob()
    transform = crypt.CryptUnprotectData if decrypt else crypt.CryptProtectData
    try:
        if not transform(c.byref(source), None, None, None, None,
                         CRYPTPROTECT_UI_FORBIDDEN, c.byref(result)):
            raise OSError("DPAPI indisponível.")
        return c.string_at(result.data, result.size)
    finally:
        c.memset(buffer, 0, len(data))
        if result.data:
            c.memset(result.data, 0, result.size)
            free(result.data)


def restrict(folder):
    descriptor = c.c_void_p()
    convert = security.ConvertStringSecurityDescriptorToSecurityDescriptorW
    convert.argtypes = [w.LPCWSTR, w.DWORD, c.POINTER(c.c_void_p), c.c_void_p]
    apply = security.SetFileSecurityW
    apply.argtypes = [w.LPCWSTR, w.DWORD, c.c_void_p]
    # DACL protegida e herdável para o proprietário e SYSTEM.
    if not convert("D:P(A;OICI;FA;;;OW)(A;OICI;FA;;;SY)", 1, c.byref(descriptor), None):
        raise OSError("Proteção do cofre indisponível.")
    try:
        if not apply(str(folder), 0x80000004, descriptor):
            raise OSError("Não foi possível restringir o cofre.")
    finally:
        free(descriptor)


class WindowsStore(ConnectionFile):
    retry_load = verify_profile = True

    def __init__(self, root=None):
        self.root = root or storage.directory("config") / "Spotify"
        super().__init__(self.root / "connection.json")
        self.secret = self.root / "authorization.bin"
        self.tasks = set()
        self.stack = ExitStack()
        self.available = False

    def acquire(self):
        if not self.available:
            storage.check_path(self.root)
            self.root.mkdir(exist_ok=True, parents=True)
            storage.check_path(self.root)
            restrict(self.root)
            self.stack.enter_context(storage.locked(self.root / "session.lock"))
            self.available = True

    def load(self):
        self.acquire()
        return super().load()

    def save(self, config):
        self.acquire()
        storage.check_path(self.path)
        super().save(config)

    def dispatch(self, operation, callback):
        async def execute():
            try:
                value = await asyncio.to_thread(operation)
            except (OSError, ValueError, RecursionError):
                callback(False, None)
            else:
                callback(True, value)
        task = asyncio.create_task(execute())
        self.tasks.add(task)
        task.add_done_callback(self.tasks.discard)

    def detect(self, callback):
        callback(self.available)

    def perform(self, action, value, callback):
        self.dispatch(lambda: self._perform(action, value), callback)

    def _perform(self, action, value=None):
        if not self.available:
            raise OSError("Cofre ocupado.")
        storage.check_path(self.secret)
        if action == "clear":
            self.secret.unlink(missing_ok=True)
            return True
        if action == "store":
            if not value or len(value) > 32768:
                raise ValueError
            storage.atomic_bytes(self.secret, MAGIC + protect(MAGIC + value.encode()))
            return True
        if action != "lookup":
            raise ValueError
        try:
            with storage.read_binary(self.secret) as handle:
                envelope = handle.read(65537)
        except FileNotFoundError:
            return None
        if len(envelope) > 65536 or not envelope.startswith(MAGIC):
            raise ValueError
        clear = protect(envelope[len(MAGIC):], decrypt=True)
        if not clear.startswith(MAGIC):
            raise ValueError
        return clear[len(MAGIC):].decode()

    async def aclose(self):
        while self.tasks:
            # gather de tarefas já concluídas pode retornar sem ceder o laço
            # aos callbacks de descarte. Remover explicitamente o lote drenado.
            batch = tuple(self.tasks)
            await asyncio.gather(*batch)
            self.tasks.difference_update(batch)
        self.available = False
        self.stack.close()
