"""Exercita o adaptador Soup com conexão e callbacks em memória."""

import json
import unittest
from unittest.mock import Mock

from great_spotify.runtime import load_manifest
from great_spotify.transport import GLib, Soup, SoupHost, MAX_PACKET_BYTES


class Socket:
    def __init__(self):
        self.handlers = {}
        self.texts = []
        self.state = Soup.WebsocketState.OPEN
        self.limit = None

    def get_state(self):
        return self.state

    def set_max_incoming_payload_size(self, value):
        self.limit = value

    def connect(self, name, callback):
        self.handlers[name] = callback

    def send_text(self, text):
        self.texts.append(json.loads(text))

    def close(self, code, _reason):
        assert code == Soup.WebsocketCloseCode.NORMAL
        self.state = Soup.WebsocketState.CLOSED
        self.handlers.get("closed", lambda _socket: None)(self)

    def deliver(self, kind, text):
        self.handlers["message"](self, kind, GLib.Bytes.new(text))


class TransportTests(unittest.TestCase):
    def setUp(self):
        self.quit = Mock()
        self.host = SoupHost(8675, "uuid do teste", load_manifest(), self.quit)
        self.host.http = Mock()
        self.host.start()
        self.args = self.host.http.websocket_connect_async.call_args.args
        self.socket = Socket()

    def deliver_connection(self):
        self.host.http.websocket_connect_finish.return_value = self.socket
        self.args[-1](self.host.http, object())

    def test_handshake_uses_loopback_and_registers_plugin(self):
        self.assertEqual(self.args[0].get_uri().to_string(), "ws://127.0.0.1:8675/")
        self.assertIs(self.args[4], self.host.cancellable)
        self.deliver_connection()
        self.assertEqual(self.socket.limit, MAX_PACKET_BYTES)
        self.assertEqual(self.socket.texts, [{"event": "registerPlugin", "uuid": "uuid do teste"}])
        self.assertTrue(self.host.registered)
        self.host.close()
        self.quit.assert_called_once()

    def test_text_and_binary_follow_the_transport_contract(self):
        self.deliver_connection()
        action = load_manifest()["Actions"][0]["UUID"]
        appearance = json.dumps({"event": "willAppear", "action": action, "context": "lcd"}).encode()
        self.socket.deliver(Soup.WebsocketDataType.BINARY, appearance)
        self.assertNotIn("lcd", self.host.session.contexts)
        self.socket.deliver(Soup.WebsocketDataType.TEXT, appearance)
        self.assertIn("lcd", self.host.session.contexts)
        self.socket.close(Soup.WebsocketCloseCode.NORMAL, None)
        self.assertFalse(self.host.session.contexts)
        self.assertTrue(self.host.cancellable.is_cancelled())
        self.quit.assert_called_once()

    def test_handshake_failure_is_reported_without_payload(self):
        self.host.http.websocket_connect_finish.side_effect = GLib.Error("mensagem privada de teste")
        with self.assertLogs("great_spotify.transport", level="WARNING") as captured:
            self.args[-1](self.host.http, object())
        self.assertEqual(captured.records[0].getMessage(), "Não foi possível conectar ao Taurilanzi.")
        self.assertFalse(self.host.registered)
        self.assertTrue(self.host.closed)
        self.quit.assert_called_once()

    def test_cancels_late_connection(self):
        self.host.close()
        self.deliver_connection()
        self.assertEqual(self.socket.state, Soup.WebsocketState.CLOSED)
        self.assertFalse(self.socket.texts)
        self.quit.assert_called_once()
