"""Acesso UI Automation x64 ao slider do Spotify, sem teclado, mouse ou foco."""
from contextlib import ExitStack, contextmanager
from ctypes import (HRESULT, OleDLL, Structure, WINFUNCTYPE, WinDLL, POINTER, byref,
                    c_double, c_int, c_uint, c_uint64, c_ubyte, c_void_p, cast,
                    create_unicode_buffer, pointer, wstring_at)
import math
import os
from pathlib import Path
import re
from typing import NamedTuple
from uuid import UUID

P = c_void_p
I = c_int
D = c_double
user = WinDLL("user32")
kernel = WinDLL("kernel32")
ole = OleDLL("ole32")
automation = WinDLL("oleaut32")
kernel.OpenProcess.restype = P
UIA_SLIDER = 50015
CONTROL_TYPE = 30003
RANGE_VALUE = 10003


class Reading(NamedTuple):
    key: tuple
    value: float
    small_change: float


def guid(value):
    return (c_ubyte * 16).from_buffer_copy(UUID(value).bytes_le)


CLIENT = guid("e22ad333-b25f-460c-83d0-0581107395c9")  # CUIAutomation8
UIA2 = guid("34723aff-0c9d-49d0-9896-7ab52df8cd8a")
RANGE = guid("59213f4f-7346-49e5-b120-80555987a148")


class Variant(Structure):
    # VARIANT VT_I4 na ABI x64.
    _fields_ = [("vt", c_uint64), ("value", I), ("padding", c_ubyte * 12)]


def call(obj, slot, *args, result=HRESULT):
    if not obj:
        raise OSError("Interface UIA ausente")
    method = WINFUNCTYPE(result, P, *map(type, args))
    return method(cast(obj, POINTER(POINTER(P)))[0][slot])(obj, *args)


def get(obj, slot, *args, kind=I):
    out = kind()
    call(obj, slot, *args, pointer(out))
    return out.value


def process(hwnd):
    pid = c_uint()
    user.GetWindowThreadProcessId(P(hwnd), byref(pid))
    handle = P(kernel.OpenProcess(0x1000, False, pid))  # QUERY_LIMITED_INFORMATION
    if not handle:
        return None
    try:
        buf = create_unicode_buffer(1024)
        size = c_uint(len(buf))
        if not kernel.QueryFullProcessImageNameW(handle, 0, buf, byref(size)):
            return None
        path = Path(buf.value)
        if path.name.casefold() != "spotify.exe":
            return None
        expected = Path(os.environ.get("APPDATA", "")) / "Spotify" / "Spotify.exe"
        if not expected.is_absolute() or path != expected:
            family = create_unicode_buffer(128)
            size = c_uint(len(family))
            if (kernel.GetPackageFamilyName(handle, byref(size), family) != 0
                    or family.value.casefold() != "spotifyab.spotifymusic_zpdnekdrzrea0"):
                return None
        started, end, system, used = (c_uint64() for _ in range(4))
        if kernel.GetProcessTimes(handle, byref(started), byref(end), byref(system), byref(used)):
            return hwnd, pid.value, started.value
    finally:
        kernel.CloseHandle(handle)


def window():
    matches = []

    @WINFUNCTYPE(I, P, P)
    def visit(hwnd, _):
        if user.IsWindowVisible(P(hwnd)):
            name = create_unicode_buffer(128)
            user.GetClassNameW(P(hwnd), name, len(name))
            if name.value.startswith("Chrome_WidgetWin_") and (key := process(hwnd)):
                matches.append(key)
        return 1

    if user.EnumWindows(visit, 0) and len(matches) == 1:
        return matches[0]


@contextmanager
def slider(hwnd):
    # Interfaces locais ao trabalhador MTA. Liberar na ordem inversa.
    with ExitStack() as stack:
        ole.CoInitializeEx(None, 0)
        stack.callback(ole.CoUninitialize)

        def own(obj):
            if not obj:
                raise OSError("Controle indisponível")
            stack.callback(call, obj, 2, result=c_uint)  # IUnknown.Release
            return obj

        def ref(obj, slot, *args):
            return own(P(get(obj, slot, *args, kind=P)))

        client = P()
        ole.CoCreateInstance(byref(CLIENT), None, 1, byref(UIA2), byref(client))
        own(client)
        call(client, 59, I(0))  # IUIAutomation2.AutoSetFocus
        call(client, 61, c_uint(900))
        call(client, 63, c_uint(900))
        root = ref(client, 6, P(hwnd))  # ElementFromHandle
        condition = ref(client, 23, I(CONTROL_TYPE), Variant(3, UIA_SLIDER))
        found = ref(root, 6, I(4), condition)  # FindAll, TreeScope_Descendants
        matches = []
        count = get(found, 3)
        if 0 < count <= 32:
            for i in range(count):
                element = ref(found, 4, I(i))
                name = P(get(element, 23, kind=P))
                try:
                    if name and re.search(r"\bvolume\b", wstring_at(name), re.I):
                        matches.append(element)
                finally:
                    automation.SysFreeString(name)
        if len(matches) != 1 or not get(matches[0], 28):  # CurrentIsEnabled
            raise OSError("Slider ausente, desabilitado ou ambíguo")
        control = ref(matches[0], 14, I(RANGE_VALUE), pointer(RANGE))
        if get(control, 5) or get(control, 7, kind=D) != 0 or get(control, 6, kind=D) != 1:
            raise OSError("RangeValue incompatível")
        yield control


def read(control):
    value = get(control, 4, kind=D)
    if not math.isfinite(value) or not 0 <= value <= 1:
        raise OSError("Valor inválido")
    return round(value, 6)  # Ruído float32, sem arredondar para o passo anunciado.


def access(expected=None, requested=None, valid=None):
    """Sem expected é somente leitura. Revalidar janela e nível antes de SetValue."""
    key = window()
    if not key:
        return None
    with slider(key[0]) as control:
        value = read(control)
        if expected is None:
            try:
                step = get(control, 9, kind=D)  # CurrentSmallChange, apenas indicativo
            except OSError:
                step = 0
            return Reading(key, value, round(step, 6) if 0 < step <= 1 else 0)
        if (key, value) != expected[:2] or window() != key or not valid():
            return False
        call(control, 3, D(requested))  # IUIAutomationRangeValuePattern.SetValue
        return True
