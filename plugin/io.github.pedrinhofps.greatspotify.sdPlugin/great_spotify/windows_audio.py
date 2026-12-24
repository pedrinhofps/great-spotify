"""Core Audio no MTA proprietário. Somente ISimpleAudioVolume tem setters."""
from contextlib import ExitStack
import ctypes as c
import os
from uuid import uuid4

from .windows_audio_state import Sample, Target, select, spotify_image
from .windows_com import F, GUID, I, P, U, Ref, Subscription, guid, invoke

ENUMERATOR = "BCDE0395-E52F-467C-8E3D-C4579291692E"
DEVICES = "A95664D2-9614-4F35-A746-DE8DB63617E6"
MANAGER = "77AA99A0-1BD6-484F-8BC7-2C654C9A9B6F"
CONTROL = "BFB7FF88-7239-4FC9-8FA2-07C950BE9C6D"
SIMPLE = "87CE5498-68D6-44E5-9215-6DA47EF883D8"
# IMMNotificationClient, IAudioSessionNotification, IAudioSessionEvents.
# PROPERTYKEY por valor é indireta na ABI x64.
OUTPUT_EVENTS = ("7991EEC9-7E89-4D85-8390-6C703CEC60C0",
                 ((P, U), (P,), (P,), (I, I, P), (P, P)))
CREATED = ("641DD20B-4D41-49CC-ABA3-174B9477BB08", ((P,),))
EVENTS = ("24918ACC-64B3-37C1-8CA9-74A66E9957A8",
          ((P, P), (P, P), (F, I, P), (U, P, U, P), (P, P), (I,), (I,)))

kernel = c.WinDLL("kernel32.dll", use_last_error=True)
kernel.OpenProcess.restype = P
kernel.OpenProcess.argtypes = [U, I, U]
kernel.GetProcessTimes.argtypes = [P, P, P, P, P]
kernel.QueryFullProcessImageNameW.argtypes = [P, U, P, P]
kernel.GetPackageFamilyName.argtypes = [P, P, P]
kernel.WaitForSingleObject.argtypes = [P, U]
kernel.CloseHandle.argtypes = [P]


def process(pid):
    handle = kernel.OpenProcess(0x101000, False, pid)  # QUERY_LIMITED_INFORMATION | SYNCHRONIZE
    if not handle:
        raise c.WinError(c.get_last_error())
    try:
        size = U(32768)
        path = c.create_unicode_buffer(size.value)
        if not kernel.QueryFullProcessImageNameW(handle, 0, path, c.byref(size)):
            raise c.WinError(c.get_last_error())
        times = (c.c_ulonglong * 4)()
        if not kernel.GetProcessTimes(handle, *(c.byref(times, i * 8) for i in range(4))):
            raise c.WinError(c.get_last_error())
        family = c.create_unicode_buffer(128)
        size.value = len(family)
        result = kernel.GetPackageFamilyName(handle, c.byref(size), family)
        if result not in (0, 15700):  # APPMODEL_ERROR_NO_PACKAGE
            raise c.WinError(result)
        if kernel.WaitForSingleObject(handle, 0) != 258:  # WAIT_TIMEOUT
            raise OSError("Processo de áudio encerrado.")
        return path.value, family.value, times[0]
    finally:
        kernel.CloseHandle(handle)


def sessions(manager):
    # GetCount habilita OnSessionCreated depois da inscrição.
    with manager.interface(5) as items:
        for i in range(items.get(3, I)):
            with items.interface(4, (I,), i) as raw, raw.query(CONTROL) as control:
                yield control


def outputs(devices):
    with devices.interface(3, (I, U), 0, 1) as items:  # eRender, DEVICE_STATE_ACTIVE
        for i in range(items.get(3, U)):
            with items.interface(4, (U,), i) as device:
                yield device.text(5), device


def read(simple):
    level = simple.get(4, F)
    if not 0 <= level <= 1:
        raise OSError("Nível inválido.")
    return level, bool(simple.get(6, I))


class CoreAudio:
    def __init__(self):
        self.context = guid(uuid4())
        self.managers = {}
        self.watches = {}
        self.pending = []
        self.devices = None
        self.notify = None
        self.writes = 0
        self.revision = 0
        self.reset = False

    def start(self, notify):
        self.notify = notify
        self.devices = Ref.create(ENUMERATOR, DEVICES)
        self.devices_watch = Subscription(self.devices, 6, OUTPUT_EVENTS, self._device)

    def _device(self, slot, *_):
        if self.notify and slot != 7:  # ignorar metadados de endpoint
            self.revision += 1
            self.reset = True
            self.notify()

    def _created(self, output, ptr):
        # O enumerador pode estar atrasado em relação à criação. Reter até
        # comparar no laço, sem registrar/remover observadores no callback.
        self.revision += 1
        generation = self.devices
        invoke(ptr, 1)
        if self.notify and generation is self.devices:
            self.pending.append((output, Ref(ptr)))
            self.notify()
        else:
            invoke(ptr, 2)

    def _changed(self, slot, *args):
        if not self.notify or slot not in (5, 7, 8, 9):
            return
        if slot == 5 and args[-1] and c.string_at(args[-1], 16) == bytes(self.context):
            return  # toda escrita própria já exige releitura
        if slot == 9:
            self.reset = True
        if slot != 5:
            self.revision += 1
        self.notify()

    def _manager(self, output, device):
        if output not in self.managers:
            with ExitStack() as stack:
                manager = stack.enter_context(device.activate(MANAGER))
                watch = Subscription(manager, 6, CREATED, lambda _, ptr: self._created(output, ptr))
                stack.callback(watch.close)
                self.managers[output] = manager, stack.pop_all()
        return self.managers[output][0]

    def _identify(self, pid, control):
        path, family, created = process(pid)
        client = spotify_image(path, family, os.environ.get("APPDATA"))
        return client, created

    def _candidate(self, output, control):
        state = control.get(3, I)
        if state == 2 or control.call(15) == 0:  # expirada ou sons do sistema
            return None
        pid = U()
        hr = control.call(14, (P,), c.byref(pid))
        if not pid.value:
            return None
        client, created = self._identify(pid.value, control)
        if not client:
            return None
        if hr != 0 or state not in (0, 1):
            raise OSError("Sessão compartilhada ou inválida.")
        group = GUID()
        control.call(8, (P,), group)
        target = Target(output, control.text(13), control.text(12), pid.value,
                        created, client, bytes(group))
        if not target.instance or not target.session:
            raise OSError("Sessão sem identidade.")
        return target, state

    def _watch(self, key, control):
        if key not in self.watches:
            with ExitStack() as stack:
                held = stack.enter_context(control.query(CONTROL))
                watch = Subscription(held, 10, EVENTS, self._changed)
                stack.callback(watch.close)
                self.watches[key] = held, stack.pop_all()

    @staticmethod
    def _prune(mapping, keep):
        for key in mapping.keys() - keep:
            mapping.pop(key)[1].close()

    def scan(self):
        if self.reset:
            self.reset = False
            self._prune(self.watches, set())
            self._prune(self.managers, set())
        found, available = {}, set()
        for output, device in outputs(self.devices):
            available.add(output)
            if output not in self.managers:
                # Repetir GetSessionEnumerator no mesmo gerenciador multiplicou
                # as notificações. Uma lista inicial e depois OnSessionCreated.
                for control in sessions(self._manager(output, device)):
                    pair = self._candidate(output, control)
                    if pair:
                        self._watch(pair[0], control)
        self._prune(self.managers, available)
        while self.pending:
            output, control = self.pending.pop()
            with control:
                if output in available:
                    with control.query(CONTROL) as current:
                        pair = self._candidate(output, current)
                        if pair:
                            self._watch(pair[0], current)
        for key, (control, _) in tuple(self.watches.items()):
            if key.output in available:
                pair = self._candidate(key.output, control)
                if pair:
                    if pair[0].instance != key.instance or pair[0].created != key.created:
                        raise OSError("Identidade de áudio mudou.")
                    self._watch(pair[0], control)
                    found[pair[0]] = pair[1]
        self._prune(self.watches, found.keys())
        key = select(found)
        if key is None:
            return None
        with self.watches[key][0].query(SIMPLE) as simple:
            return Sample(key, *read(simple))

    def write(self, expected, field, value):
        # Nunca usar o índice da enumeração, o endpoint padrão ou o foco.
        revision = self.revision
        if self.reset or self.scan() != expected:
            return False
        key = expected.target
        control = self.watches[key][0]
        with control.query(SIMPLE) as simple:
            pair = self._candidate(key.output, control)
            if not pair or pair[0] != key or read(simple) != (expected.level, expected.muted):
                return False
            if self.revision != revision:
                return False
            if field == "level" and 0 <= value <= 1:
                self.writes += 1
                simple.call(3, (F, P), value, self.context)
            elif field == "muted" and type(value) is bool:
                self.writes += 1
                simple.call(5, (I, P), value, self.context)
            else:
                raise ValueError("Ajuste inválido.")
        return True

    def close(self):
        self.notify = None
        self._prune(self.watches, set())
        self._prune(self.managers, set())
        if self.devices:
            if hasattr(self, "devices_watch"):
                self.devices_watch.close()
            self.devices.close()
            self.devices = None
        while self.pending:
            self.pending.pop()[1].close()
