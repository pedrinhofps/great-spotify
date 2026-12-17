"""Testes de variantes Gio/GLib e simulação do transporte sem sockets."""

import unittest
from unittest.mock import Mock, patch

from gi.repository import Gio, GLib

from great_spotify.mpris import Failure, Interface, RETRY_SECONDS
from great_spotify.mpris_bus import DBUS, BUS_PATH, INTROSPECTABLE, PATH, PROPERTIES, SessionBus, classify, read_interface
from great_spotify.mpris_state import PLAYER, ROOT, SPOTIFY

OWNER = ":1.42"
XML = f"""<node><interface name="{PLAYER}">
  <method name="Play"/>
  <method name="Seek"><arg type="x" direction="in"/></method>
  <method name="SetPosition"><arg type="s" direction="in"/></method>
  <property name="Volume" type="d" access="readwrite"/>
  <property name="Shuffle" type="b" access="read"/>
  <property name="LoopStatus" type="i" access="readwrite"/>
</interface></node>"""


class GioUnitTests(unittest.TestCase):
    def test_introspection_requires_matching_signatures_and_write_access(self):
        self.assertEqual(read_interface(XML), Interface(frozenset({"Play", "Seek"}), frozenset({"Volume"})))
        for xml in ("incompleto <", "<node/>", " " * (256 * 1024 + 1)):
            with self.subTest(size=len(xml)):
                self.assertIsNone(read_interface(xml))

    def test_classify_dbus_errors_without_propagating_details(self):
        for name, expected in (
            ("NameHasNoOwner", Failure.MISSING), ("ServiceUnknown", Failure.MISSING),
            ("UnknownProperty", Failure.UNSUPPORTED), ("UnknownMethod", Failure.UNSUPPORTED),
            ("PropertyReadOnly", Failure.UNSUPPORTED), ("NotSupported", Failure.UNSUPPORTED),
            ("AccessDenied", Failure.DENIED), ("NoReply", Failure.TIMEOUT), ("Failed", Failure.OTHER),
        ):
            with self.subTest(name=name):
                error = Gio.DBusError.new_for_dbus_error(f"{DBUS}.Error.{name}", "Detalhe fictício")
                self.assertIs(classify(error), expected)
        timeout = GLib.Error.new_literal(Gio.io_error_quark(), "Detalhe fictício", Gio.IOErrorEnum.TIMED_OUT)
        self.assertIs(classify(timeout), Failure.TIMEOUT)


class GioTransportTests(unittest.TestCase):
    def setUp(self):
        self.connection = Mock()
        self.connection.is_closed.return_value = False
        self.connection.connect.return_value = 25
        self.connection.signal_subscribe.side_effect = range(500, 510)
        self.service = Mock()
        self.bus = SessionBus()
        self.addCleanup(self.bus.stop)
        self.bus_get = self.activate(patch.object(Gio, "bus_get"))
        self.finish = self.activate(patch.object(Gio, "bus_get_finish", return_value=self.connection))
        self.timer = self.activate(patch("great_spotify.mpris_bus.schedule"))
        self.bus.start(self.service)

    def activate(self, replacement):
        self.addCleanup(replacement.stop)
        return replacement.start()

    def connect(self):
        self.bus_get.call_args.args[2](None, object())

    def test_subscribes_once_before_discovery_and_reconnects_after_close(self):
        self.connect()
        self.service.bus_ready.assert_called_once()
        self.connection.set_exit_on_close.assert_called_once_with(False)
        subscriptions = self.connection.signal_subscribe.call_args_list
        self.assertEqual(len(subscriptions), 3)
        self.assertEqual(subscriptions[0].args[:6], (
            DBUS, DBUS, "NameOwnerChanged", BUS_PATH, ROOT, Gio.DBusSignalFlags.MATCH_ARG0_NAMESPACE,
        ))
        self.assertEqual(subscriptions[1].args[1:5], (PROPERTIES, "PropertiesChanged", PATH, PLAYER))
        self.assertEqual(subscriptions[2].args[1:5], (PLAYER, "Seeked", PATH, None))
        cancellable = self.bus.cancellable
        closed = self.connection.connect.call_args.args[1]
        closed(self.connection, True, None)
        self.assertTrue(cancellable.is_cancelled())
        self.assertEqual(self.connection.signal_unsubscribe.call_count, 3)
        self.service.bus_lost.assert_called_once()
        seconds, retry = self.timer.call_args.args
        self.assertEqual(seconds, RETRY_SECONDS)
        retry()
        self.connect()
        self.assertEqual(self.service.bus_ready.call_count, 2)
        self.assertEqual(self.bus_get.call_count, 2)

    def test_connect_failure_retries_and_stop_cancels_retry_and_pending_call(self):
        self.finish.side_effect = GLib.Error.new_literal(Gio.io_error_quark(), "Teste", Gio.IOErrorEnum.FAILED)
        self.connect()
        self.service.bus_ready.assert_not_called()
        cancel_retry = self.timer.return_value
        self.assertEqual(self.timer.call_args.args[0], RETRY_SECONDS)
        self.bus.stop()
        cancel_retry.assert_called_once()
        self.bus.start(self.service)
        self.finish.side_effect = None
        self.connect()
        reply = Mock()
        self.bus.call(OWNER, "Pause", (), reply)
        finished = self.connection.call.call_args.args[-1]
        self.bus.stop()
        self.connection.call_finish.return_value = GLib.Variant("()", ())
        finished(self.connection, object())
        reply.assert_not_called()

    def test_signal_signatures_and_player_interface_are_checked(self):
        self.connect()
        deliver = self.connection.signal_subscribe.call_args.args[-1]
        deliver(self.connection, DBUS, BUS_PATH, DBUS, "NameOwnerChanged",
                GLib.Variant("(sss)", (SPOTIFY, "", OWNER)), None)
        self.service.owner_changed.assert_called_once_with(SPOTIFY, "", OWNER)
        deliver(self.connection, OWNER, PATH, PROPERTIES, "PropertiesChanged",
                GLib.Variant("(sa{sv}as)", (PLAYER, {"Shuffle": GLib.Variant("b", True)}, ["Volume"])), None)
        self.service.properties_changed.assert_called_once_with(OWNER, {"Shuffle": True}, ["Volume"])
        deliver(self.connection, OWNER, PATH, PROPERTIES, "PropertiesChanged",
                GLib.Variant("(sa{sv}as)", (ROOT, {}, ["Volume"])), None)
        deliver(self.connection, OWNER, PATH, PLAYER, "Seeked", GLib.Variant("(i)", (42,)), None)
        self.service.seeked.assert_not_called()
        deliver(self.connection, OWNER, PATH, PLAYER, "Seeked", GLib.Variant("(x)", (42,)), None)
        self.service.seeked.assert_called_once_with(OWNER, 42)
        self.service.properties_changed.assert_called_once()

    def test_gio_can_deliver_properties_changed_without_user_data(self):
        self.connect()
        deliver = self.connection.signal_subscribe.call_args_list[1].args[-1]
        deliver(self.connection, OWNER, PATH, PROPERTIES, "PropertiesChanged",
                GLib.Variant("(sa{sv}as)", (PLAYER, {"Volume": GLib.Variant("d", 0.76)}, [])))
        self.service.properties_changed.assert_called_once_with(OWNER, {"Volume": 0.76}, [])

    def test_marshals_commands_and_reads_with_no_auto_activation(self):
        self.connect()
        for owner, method, args, interface, signature, payload, output, value in (
            ("", "ListNames", (), DBUS, None, None, "(as)", [SPOTIFY]),
            ("", "GetNameOwner", (SPOTIFY,), DBUS, "(s)", (SPOTIFY,), "(s)", OWNER),
            (OWNER, "Introspect", (), INTROSPECTABLE, None, None, "(s)", XML),
            (OWNER, "GetAll", (), PROPERTIES, "(s)", (PLAYER,), "(a{sv})", {"Volume": GLib.Variant("d", 0.5)}),
            (OWNER, "Get", ("Position",), PROPERTIES, "(ss)", (PLAYER, "Position"), "(v)", GLib.Variant("x", 42)),
            (OWNER, "Set", ("Volume", "d", 0.8), PROPERTIES, "(ssv)", (PLAYER, "Volume", 0.8), "()", None),
            (OWNER, "Set", ("Shuffle", "b", True), PROPERTIES, "(ssv)", (PLAYER, "Shuffle", True), "()", None),
            (OWNER, "Set", ("LoopStatus", "s", "Track"), PROPERTIES, "(ssv)", (PLAYER, "LoopStatus", "Track"), "()", None),
            (OWNER, "SetPosition", ("/spotify/track/x", 42), PLAYER, "(ox)", ("/spotify/track/x", 42), "()", None),
            (OWNER, "Seek", (-42,), PLAYER, "(x)", (-42,), "()", None),
            (OWNER, "Pause", (), PLAYER, None, None, "()", None),
        ):
            with self.subTest(method=method, args=args):
                reply = Mock()
                self.bus.call(owner, method, args, reply)
                sent = self.connection.call.call_args.args
                destination, path = (owner, PATH) if owner else (DBUS, BUS_PATH)
                self.assertEqual(sent[:4], (destination, path, interface, method))
                self.assertEqual(sent[4].get_type_string() if sent[4] is not None else None, signature)
                self.assertEqual(sent[4].unpack() if sent[4] is not None else None, payload)
                self.assertEqual(sent[5].dup_string(), output)
                self.assertEqual(sent[6], Gio.DBusCallFlags.NO_AUTO_START)
                self.assertEqual(sent[7], 1500)
                result = GLib.Variant(output, () if output == "()" else (value,))
                self.connection.call_finish.return_value = result
                sent[-1](self.connection, object())
                expected = result.unpack()[0] if output != "()" else None
                reply.assert_called_once_with(read_interface(XML) if method == "Introspect" else expected, None)


if __name__ == "__main__":
    unittest.main()
