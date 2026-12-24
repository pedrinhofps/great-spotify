"""ABI COM x64 do mixer. Assinaturas fixas inclusive para float e BOOL."""
import ctypes as c
from functools import cache
from uuid import UUID

P, I, U, F = c.c_void_p, c.c_int, c.c_uint, c.c_float
GUID = c.c_ubyte * 16
ole = c.WinDLL("ole32.dll")
ole.CoCreateInstance.argtypes = [P, P, U, P, P]
ole.CoTaskMemFree.argtypes = [P]
ole.CoTaskMemFree.restype = None


def guid(value):
    return GUID.from_buffer_copy(UUID(str(value)).bytes_le)


def check(hr):
    if hr < 0:
        raise OSError(hr, "Falha no Core Audio.")
    return hr


@cache
def prototype(types):
    return c.WINFUNCTYPE(I, P, *types)


def invoke(ptr, slot, types=(), *args):
    address = c.cast(ptr, c.POINTER(c.POINTER(P)))[0][slot]
    return check(prototype(types)(address)(ptr, *args))


class Ref:
    """Uma referência possuída. Liberar no MTA que obteve a interface."""
    def __init__(self, ptr):
        if not ptr:
            raise OSError("Interface COM ausente.")
        self.ptr = ptr

    @classmethod
    def create(cls, clsid, iid):
        ptr = P()
        check(ole.CoCreateInstance(guid(clsid), None, 1, guid(iid), c.byref(ptr)))
        return cls(ptr.value)

    def call(self, slot, types=(), *args):
        return invoke(self.ptr, slot, types, *args)

    def get(self, slot, kind, types=(), *args):
        value = kind()
        self.call(slot, (*types, P), *args, c.byref(value))
        return value.value

    def text(self, slot):
        ptr = self.get(slot, P)
        if not ptr:
            raise OSError("Identificador de áudio ausente.")
        try:
            return c.wstring_at(ptr)
        finally:
            ole.CoTaskMemFree(ptr)

    def interface(self, slot, types=(), *args):
        return Ref(self.get(slot, P, types, *args))

    def query(self, iid):
        return self.interface(0, (P,), guid(iid))

    def activate(self, iid):
        return self.interface(3, (P, U, P), guid(iid), 23, None)

    def close(self):
        if self.ptr:
            self.call(2)
            self.ptr = None

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()


# As vtables vivem pelo processo. O registro segura cada objeto até o último
# Release, inclusive se houver uma notificação em trânsito no encerramento.
_live = {}
UNKNOWN = bytes(guid("00000000-0000-0000-C000-000000000046"))


def _add(ptr):
    sink = _live[ptr]
    sink.count += 1
    return sink.count


def _release(ptr):
    sink = _live[ptr]
    sink.count -= 1
    if not sink.count:
        del _live[ptr]
    return sink.count


def _query(ptr, iid, out):
    dest = c.cast(out, c.POINTER(P))
    if c.string_at(iid, 16) in (UNKNOWN, _live[ptr].iid):
        _add(ptr)
        dest[0] = ptr
        return 0
    dest[0] = None
    return -2147467262  # E_NOINTERFACE


@cache
def _table(signatures):
    def callback(index):
        def notify(ptr, *args):
            receive = _live[ptr].receive
            if receive:
                try:
                    receive(index, *args)
                except (RuntimeError, OSError):
                    return -2147467259
            return 0
        return notify

    methods = [prototype((P, P))(_query), prototype(())(_add), prototype(())(_release)]
    methods.extend(prototype(types)(callback(i)) for i, types in enumerate(signatures, 3))
    return (P * len(methods))(*(c.cast(fn, P) for fn in methods)), methods


class Subscription:
    def __init__(self, source, slot, spec, receive):
        iid, signatures = spec
        self.iid = bytes(guid(iid))
        self.obj = c.pointer(_table(signatures)[0])
        self.ptr = c.addressof(self.obj)
        self.count = 1
        self.receive = receive
        self.source, self.slot = source, slot
        _live[self.ptr] = self
        try:
            source.call(slot, (P,), self.ptr)
        except OSError:
            self.receive = None
            _release(self.ptr)
            raise

    def close(self):
        if self.receive is not None:
            self.receive = None
            try:
                self.source.call(self.slot + 1, (P,), self.ptr)
            except OSError:
                # IMMDeviceEnumerator não faz AddRef. Se não foi possível
                # desinscrever, conservar o receptor inerte evita uso após free.
                if self.slot == 6:
                    return
            _release(self.ptr)
