"""WebSocket de loopback. Uma sessão e uma fila descartável por conexão."""
import asyncio
from collections.abc import Callable
import json

from .protocol import MAX_PACKET_BYTES, valid_id
from .services import Session, Unavailable


class Outbox:
    def __init__(self):
        self.queue = asyncio.Queue(maxsize=32)
        self.active = True
        self.image_guard = None
        self.failed = asyncio.Event()

    def send(self, message):
        if not self.active:
            return False
        try:
            raw = json.dumps(message, separators=(",", ":"), allow_nan=False, ensure_ascii=False)
            if len(raw.encode("utf8")) > MAX_PACKET_BYTES:
                raise ValueError
            guard = None
            if self.image_guard and message.get("event") == "setImage":
                guard = self.image_guard(message["context"])
            self.queue.put_nowait((raw, guard))
        except (TypeError, ValueError, RecursionError, asyncio.QueueFull):
            self.active = False
            self.failed.set()
            return False
        return True

    async def write(self, socket):
        while True:
            raw, guard = await self.queue.get()
            if guard is None or guard():
                await socket.send(raw)


async def exchange(socket, uuid, factory):
    out = Outbox()
    session = factory(out.send)
    out.image_guard = getattr(session, "image_guard", None)
    tasks = []

    async def read():
        async for message in socket:
            session.receive(message.encode("utf8") if isinstance(message, str) else message)

    try:
        if not session.open(uuid):
            raise Unavailable("A sessão recusou o registro.")
        tasks = [asyncio.create_task(job) for job in (out.write(socket), read(), out.failed.wait())]
        done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        for task in done:
            task.result()
        if out.failed.is_set():
            raise Unavailable("Mensagem inválida ou fila do host cheia.")
    finally:
        out.active = False
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        session.disconnect()


async def serve_host(port: int, uuid: str, factory: Callable[[Callable[[dict], bool]], Session],
                     *, retries=2, delay=0.25):
    """Encerra no fechamento normal. Cancelar a tarefa também fecha o socket."""
    if type(port) is not int or not 0 < port <= 65535 or not valid_id(uuid):
        raise ValueError("Porta ou UUID inválido.")
    if type(retries) is not int or not 0 <= retries <= 5 or not 0 <= delay <= 5:
        raise ValueError("Tentativas ou intervalo inválido.")
    try:
        from websockets import __version__
        if int(__version__.split(".")[0]) < 15:
            raise ImportError
        from websockets.asyncio.client import connect
        from websockets.exceptions import ConnectionClosedError, ConnectionClosedOK, InvalidHandshake
    except ImportError as exc:
        raise Unavailable("Instale websockets >= 15 no ambiente de desenvolvimento.") from exc
    for attempt in range(retries + 1):
        try:
            async with connect(f"ws://127.0.0.1:{port}", proxy=None, compression=None,
                               max_size=MAX_PACKET_BYTES, open_timeout=4, close_timeout=2) as socket:
                await exchange(socket, uuid, factory)
            return
        except ConnectionClosedOK:
            return
        except (OSError, asyncio.TimeoutError, InvalidHandshake, ConnectionClosedError) as exc:
            if attempt == retries:
                raise Unavailable("Conexão local com o host interrompida.") from exc
            await asyncio.sleep(delay * 2**attempt)


async def taurilanzi(argv, factory):
    from .__main__ import host_options
    options = host_options(argv)
    if options is None:
        raise ValueError("Argumentos inválidos do Taurilanzi.")
    await serve_host(options.port, options.pluginUUID, factory)
