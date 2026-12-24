"""Medição local do processo do laboratório."""
import ctypes
import gc
import os


def resources():
    gc.collect()
    pointer = ctypes.c_void_p
    data = (ctypes.c_size_t * 12)()
    if not ctypes.windll.psapi.GetProcessMemoryInfo(pointer(-1), ctypes.byref(data), ctypes.sizeof(data)):
        raise ctypes.WinError()
    kernel = ctypes.windll.kernel32
    kernel.CreateToolhelp32Snapshot.restype = pointer
    snapshot = pointer(kernel.CreateToolhelp32Snapshot(4, 0))
    record = (ctypes.c_uint * 7)(28)
    threads = 0
    try:
        valid = kernel.Thread32First(snapshot, ctypes.byref(record))
        while valid:
            threads += record[3] == os.getpid()
            valid = kernel.Thread32Next(snapshot, ctypes.byref(record))
    finally:
        kernel.CloseHandle(snapshot)
    return dict(ws=data[2], private=data[9], peak=data[1], threads=threads)
