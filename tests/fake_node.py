"""A stand-in for the serial service of a NODE."""

from __future__ import annotations

import asyncio
from contextlib import suppress

from custom_components.mygekko_node.node.protocol import (
    GREETING_SIZE,
    KIND_REPLY,
    Field,
    Message,
    MessageDecoder,
    decode_greeting,
    encode_greeting,
    encode_message,
)

NODE_VERSION = "643611"
HANDLE = 10


class FakeNode:
    """Serve the serial ports of a NODE; every port carries the same data."""

    def __init__(self) -> None:
        """Start without data on the port."""
        self.calls: list[Message] = []
        self.client_version: str | None = None
        self.written = bytearray()
        self.port_count = 2
        self.connections = 0
        self._incoming = bytearray()
        self._server: asyncio.Server | None = None
        self._writers: list[asyncio.StreamWriter] = []
        self._stopping = False

    async def start(self) -> None:
        """Listen on a free local port."""
        self._server = await asyncio.start_server(self._serve, "127.0.0.1", 0)

    @property
    def tcp_port(self) -> int:
        """Return the port the node listens on."""
        assert self._server is not None
        return self._server.sockets[0].getsockname()[1]

    @property
    def host(self) -> str:
        """Return the address the node listens on."""
        return "127.0.0.1"

    @property
    def url(self) -> str:
        """Return the address of COM port 1."""
        return f"mygekko-node://127.0.0.1:{self.tcp_port}?com=1"

    @property
    def call_names(self) -> list[str]:
        """Return the names of the calls received so far."""
        return [call.name for call in self.calls]

    def feed(self, data: bytes) -> None:
        """Let the device on the port send data."""
        self._incoming += data

    def drop_connections(self) -> None:
        """Cut every connection, like a node that loses power."""
        for writer in self._writers:
            writer.transport.abort()

    async def stop(self) -> None:
        """Stop listening and cut the connections."""
        self._stopping = True
        self.drop_connections()
        if self._server is not None:
            self._server.close()
            with suppress(OSError, TimeoutError):
                async with asyncio.timeout(2):
                    await self._server.wait_closed()

    async def _serve(
        self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> None:
        if self._stopping:
            # Accepted just before the node stopped.
            writer.transport.abort()
            return
        self.connections += 1
        self._writers.append(writer)
        decoder = MessageDecoder()
        try:
            writer.write(encode_greeting(NODE_VERSION))
            self.client_version = decode_greeting(
                await reader.readexactly(GREETING_SIZE)
            )
            while data := await reader.read(4096):
                for call in decoder.feed(data):
                    self.calls.append(call)
                    writer.write(
                        encode_message(Message("", KIND_REPLY, self._answer(call)))
                    )
                await writer.drain()
        except asyncio.IncompleteReadError, OSError:
            pass
        finally:
            writer.close()

    def _answer(self, call: Message) -> tuple[Field, ...]:
        if call.name == "open":
            index = call.fields[0]
            assert isinstance(index, int)
            return (HANDLE if index < self.port_count else -1 & 0xFFFFFFFF,)
        if call.name == "ioctl":
            return (5,)
        if call.name == "write":
            data = call.fields[2]
            assert isinstance(data, bytes)
            self.written += data
            return (len(data),)
        if call.name == "read":
            size = call.fields[1]
            assert isinstance(size, int)
            if not self._incoming:
                return (-1 & 0xFFFFFFFF, b"\x00")
            chunk = bytes(self._incoming[:size])
            del self._incoming[:size]
            return (len(chunk), chunk)
        return (0,)
