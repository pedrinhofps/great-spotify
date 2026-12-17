"""Transporte loopback Soup 3, adaptado do MPRIS Now Playing (MIT)."""

import json
import logging
from collections.abc import Callable

import gi

gi.require_version("Soup", "3.0")
from gi.repository import Gio, GLib, Soup

from .controls import PlaybackControls
from .mpris import MprisService
from .protocol import MAX_PACKET_BYTES
from .render import VisualEngine
from .runtime import HostSession

LOG = logging.getLogger(__name__)


class SoupHost:
    def __init__(
        self, port: int, uuid: str, manifest: dict, on_close: Callable[[], None],
        *, media: MprisService | None = None, controls: PlaybackControls | None = None,
        visual: VisualEngine | None = None, lcd_enabled: bool = False, spotify=None, library=None, playlists=None,
    ) -> None:
        self.url = f"ws://127.0.0.1:{port}/"
        self.uuid = uuid
        self.on_close = on_close
        self.cancellable = Gio.Cancellable()
        self.http = Soup.Session(timeout=5)
        self.http.set_proxy_resolver(Gio.SimpleProxyResolver.new(None, None))
        self.socket: Soup.WebsocketConnection | None = None
        self.closed = False
        self.registered = False
        self.session = HostSession(manifest, self._send, media=media, controls=controls,
                                   visual=visual, lcd_enabled=lcd_enabled, spotify=spotify, library=library,
                                   playlists=playlists)

    def start(self) -> None:
        request = Soup.Message.new("GET", self.url)
        self.http.websocket_connect_async(
            request, None, None, GLib.PRIORITY_DEFAULT, self.cancellable, self._connected,
        )

    def _connected(self, http: Soup.Session, result: Gio.AsyncResult) -> None:
        try:
            socket = http.websocket_connect_finish(result)
        except GLib.Error:
            if not self.closed:
                LOG.warning("Não foi possível conectar ao Taurilanzi.")
                self.close()
            return
        if self.closed:
            socket.close(Soup.WebsocketCloseCode.NORMAL, None)
            return
        self.socket = socket
        socket.set_max_incoming_payload_size(MAX_PACKET_BYTES)
        socket.connect("message", self._receive)
        socket.connect("closed", self._socket_closed)
        self.registered = self.session.open(self.uuid)
        if not self.registered:
            self.close()

    def _receive(self, socket: Soup.WebsocketConnection, kind: int, data: GLib.Bytes) -> None:
        if socket is self.socket and kind == Soup.WebsocketDataType.TEXT:
            self.session.receive(data.get_data())

    def _socket_closed(self, socket: Soup.WebsocketConnection) -> None:
        if socket is self.socket:
            LOG.warning("Conexão com o Taurilanzi encerrada.")
            self.close()

    def _send(self, packet: dict) -> bool:
        socket = self.socket
        if socket is None or socket.get_state() != Soup.WebsocketState.OPEN:
            self.close()
            return False
        try:
            socket.send_text(json.dumps(packet, separators=(",", ":")))
        except GLib.Error:
            LOG.warning("Falha ao enviar uma mensagem ao Taurilanzi.")
            self.close()
            return False
        return True

    def close(self) -> None:
        if self.closed:
            return
        self.closed = True
        self.session.disconnect()
        self.cancellable.cancel()
        socket, self.socket = self.socket, None
        if socket is not None and socket.get_state() == Soup.WebsocketState.OPEN:
            socket.close(Soup.WebsocketCloseCode.NORMAL, None)
        self.on_close()
