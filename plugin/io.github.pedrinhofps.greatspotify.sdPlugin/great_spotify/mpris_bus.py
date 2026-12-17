"""Transporte Gio para o barramento de sessão, baseado no MPRIS Now Playing (MIT)."""

from __future__ import annotations

from collections.abc import Callable

from gi.repository import Gio, GLib

from .mpris import Failure, Interface, MprisService, Reply, RETRY_SECONDS
from .mpris_state import CONTROL_FLAGS, OPTIONAL_WRITES, PLAYER, ROOT

DBUS = "org.freedesktop.DBus"
BUS_PATH = "/org/freedesktop/DBus"
PROPERTIES = DBUS + ".Properties"
INTROSPECTABLE = DBUS + ".Introspectable"
PATH = "/org/mpris/MediaPlayer2"
CALL_TIMEOUT_MS = 1500
PLAYER_ARGUMENTS = {"Seek": "x", "SetPosition": "ox"}
SIGNATURES = {"NameOwnerChanged": "(sss)", "PropertiesChanged": "(sa{sv}as)", "Seeked": "(x)"}


def schedule(seconds: int, run: Callable[[], None]) -> Callable[[], None]:
    def invoke():
        run()
        return GLib.SOURCE_REMOVE

    source = GLib.timeout_add_seconds(seconds, invoke) if seconds else GLib.idle_add(invoke)
    return lambda: GLib.source_remove(source)


def read_interface(xml: str) -> Interface | None:
    if len(xml) > 256 * 1024:
        return None
    try:
        node = Gio.DBusNodeInfo.new_for_xml(xml)
    except GLib.Error:
        return None
    interface = node.lookup_interface(PLAYER)
    if interface is None:
        return None

    methods = set()
    for method in interface.methods or ():
        if method.name in CONTROL_FLAGS and not method.out_args:
            arguments = "".join(arg.signature for arg in method.in_args or ())
            if arguments == PLAYER_ARGUMENTS.get(method.name, ""):
                methods.add(method.name)

    writable = {
        prop.name for prop in interface.properties or ()
        if OPTIONAL_WRITES.get(prop.name) == prop.signature
        and prop.flags & Gio.DBusPropertyInfoFlags.WRITABLE
    }
    return Interface(frozenset(methods), frozenset(writable))


def classify(error: GLib.Error) -> Failure:
    if error.matches(Gio.io_error_quark(), Gio.IOErrorEnum.TIMED_OUT):
        return Failure.TIMEOUT
    name = Gio.DBusError.get_remote_error(error)
    if name in (DBUS + ".Error.NameHasNoOwner", DBUS + ".Error.ServiceUnknown",
                DBUS + ".Error.Disconnected"):
        return Failure.MISSING
    if name in (DBUS + ".Error.UnknownMethod", DBUS + ".Error.UnknownProperty",
                DBUS + ".Error.UnknownInterface", DBUS + ".Error.PropertyReadOnly",
                DBUS + ".Error.NotSupported"):
        return Failure.UNSUPPORTED
    if name == DBUS + ".Error.AccessDenied":
        return Failure.DENIED
    if name in (DBUS + ".Error.NoReply", DBUS + ".Error.Timeout", DBUS + ".Error.TimedOut"):
        return Failure.TIMEOUT
    return Failure.OTHER


class SessionBus:
    def __init__(self) -> None:
        self.service: MprisService | None = None
        self.connection: Gio.DBusConnection | None = None
        self.cancellable: Gio.Cancellable | None = None
        self.closed_handler: int | None = None
        self.subscriptions: list[int] = []
        self.cancel_retry: Callable[[], None] | None = None

    def start(self, service: MprisService) -> None:
        self.service = service
        self._connect()

    def _connect(self) -> None:
        self.cancel_retry = None
        self.cancellable = cancellable = Gio.Cancellable()

        def connected(_source, result):
            try:
                connection = Gio.bus_get_finish(result)
            except GLib.Error:
                if self.cancellable is cancellable:
                    self.cancel_retry = schedule(RETRY_SECONDS, self._connect)
                return
            if self.cancellable is not cancellable:
                return
            if connection.is_closed():
                self.cancel_retry = schedule(RETRY_SECONDS, self._connect)
                return

            connection.set_exit_on_close(False)
            self.connection = connection
            self.closed_handler = connection.connect("closed", self._closed)
            for sender, interface, member, path, arg0, flags in (
                (DBUS, DBUS, "NameOwnerChanged", BUS_PATH, ROOT, Gio.DBusSignalFlags.MATCH_ARG0_NAMESPACE),
                (None, PROPERTIES, "PropertiesChanged", PATH, PLAYER, Gio.DBusSignalFlags.NONE),
                (None, PLAYER, "Seeked", PATH, None, Gio.DBusSignalFlags.NONE),
            ):
                self.subscriptions.append(connection.signal_subscribe(
                    sender, interface, member, path, arg0, flags, self._signal,
                ))
            self.service.bus_ready()

        Gio.bus_get(Gio.BusType.SESSION, cancellable, connected)

    def _closed(self, connection, _remote, _error) -> None:
        if connection is self.connection:
            self._detach()
            self.cancel_retry = schedule(RETRY_SECONDS, self._connect)
            self.service.bus_lost()

    def _detach(self) -> None:
        connection, self.connection = self.connection, None
        cancellable, self.cancellable = self.cancellable, None
        if cancellable is not None:
            cancellable.cancel()
        if connection is not None:
            connection.disconnect(self.closed_handler)
            for token in self.subscriptions:
                connection.signal_unsubscribe(token)
        self.closed_handler = None
        self.subscriptions.clear()

    def stop(self) -> None:
        self._detach()
        if self.cancel_retry is not None:
            self.cancel_retry()
            self.cancel_retry = None
        self.service = None

    def _signal(self, connection, sender, _path, _interface, member, params, _data=None) -> None:
        if connection is not self.connection or params.get_type_string() != SIGNATURES.get(member):
            return
        if member == "NameOwnerChanged":
            self.service.owner_changed(*params.unpack())
        elif member == "PropertiesChanged":
            interface, changed, invalidated = params.unpack()
            if interface == PLAYER:
                self.service.properties_changed(sender, changed, invalidated)
        elif member == "Seeked":
            self.service.seeked(sender, params.unpack()[0])

    def call(self, owner: str, method: str, args: tuple, reply: Reply) -> None:
        connection = self.connection
        if connection is None:
            reply(None, Failure.MISSING)
            return

        destination, path, interface, inputs, output = owner, PATH, PLAYER, None, "()"
        if method == "ListNames":
            destination, path, interface, output = DBUS, BUS_PATH, DBUS, "(as)"
        elif method == "GetNameOwner":
            destination, path, interface, output = DBUS, BUS_PATH, DBUS, "(s)"
            inputs = GLib.Variant("(s)", args)
        elif method == "Introspect":
            interface, output = INTROSPECTABLE, "(s)"
        elif method == "GetAll":
            interface, output = PROPERTIES, "(a{sv})"
            inputs = GLib.Variant("(s)", (PLAYER,))
        elif method == "Get":
            interface, output = PROPERTIES, "(v)"
            inputs = GLib.Variant("(ss)", (PLAYER, *args))
        elif method == "Set":
            interface = PROPERTIES
            name, signature, value = args
            inputs = GLib.Variant("(ssv)", (PLAYER, name, GLib.Variant(signature, value)))
        elif method in PLAYER_ARGUMENTS:
            inputs = GLib.Variant("(" + PLAYER_ARGUMENTS[method] + ")", args)

        def finished(source, result):
            try:
                values = source.call_finish(result).unpack()
            except GLib.Error as error:
                if connection is self.connection:
                    reply(None, classify(error))
                return
            if connection is self.connection:
                value = values[0] if values else None
                if method == "Introspect":
                    value = read_interface(value)
                    if value is None:
                        reply(None, Failure.UNSUPPORTED)
                        return
                reply(value, None)

        connection.call(
            destination, path, interface, method, inputs, GLib.VariantType.new(output),
            Gio.DBusCallFlags.NO_AUTO_START, CALL_TIMEOUT_MS, self.cancellable, finished,
        )
