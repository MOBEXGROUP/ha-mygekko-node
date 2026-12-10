"""Client for one serial port of a myGEKKO NODE."""

from __future__ import annotations

import asyncio
from contextlib import suppress
import logging

from .errors import NodeCallError, NodeError, NodeProtocolError
from .protocol import (
    GREETING_SIZE,
    KIND_CALL,
    KIND_REPLY,
    Field,
    Int64,
    Message,
    MessageDecoder,
    decode_greeting,
    encode_greeting,
    encode_message,
    signed32,
)
from .settings import SerialSettings, Termios

_LOGGER = logging.getLogger(__name__)

DEFAULT_TCP_PORT = 6001
DEFAULT_CONNECT_TIMEOUT = 10.0
DEFAULT_CALL_TIMEOUT = 5.0

# Version string a controller sends in its greeting.
CLIENT_VERSION = "764809"

# O_RDWR | O_NOCTTY | O_NONBLOCK | O_SYNC, as sent by a controller.
_OPEN_FLAGS = 0x101902
# TIOCSRS485, sent by a controller right after opening a port.
_IOCTL_RS485 = 0x542F
_TCIFLUSH = 0
_TCSANOW = 0

# A controller asks for this many bytes at once.
READ_SIZE = 255
_WRITE_SIZE = 255


class NodePort:
    """A serial port of a node, reached over the network.

    The node hands each byte to the first client that reads it. Only one
    client can use a port at a time.
    """

    def __init__(
        self,
        host: str,
        tcp_port: int = DEFAULT_TCP_PORT,
        *,
        com_port: int = 1,
        connect_timeout: float | None = DEFAULT_CONNECT_TIMEOUT,
        call_timeout: float | None = DEFAULT_CALL_TIMEOUT,
    ) -> None:
        """Describe the port; :meth:`open` connects to it."""
        if com_port < 1:
            raise ValueError(f"COM ports are numbered from 1, got {com_port}")
        self._host = host
        self._tcp_port = tcp_port
        self._com_port = com_port
        self._connect_timeout = connect_timeout
        self._call_timeout = call_timeout

        self._reader: asyncio.StreamReader | None = None
        self._writer: asyncio.StreamWriter | None = None
        self._decoder = MessageDecoder()
        self._pending: list[Message] = []
        self._lock = asyncio.Lock()
        self._handle: int | None = None
        self._node_version: str | None = None

    @property
    def node_version(self) -> str | None:
        """Version string the node sent in its greeting."""
        return self._node_version

    @property
    def is_open(self) -> bool:
        """Return whether the port is open."""
        return self._handle is not None

    async def open(self, settings: SerialSettings) -> None:
        """Connect to the node, open the port and apply the settings."""
        termios = settings.termios()
        try:
            async with asyncio.timeout(self._connect_timeout):
                self._reader, self._writer = await asyncio.open_connection(
                    self._host, self._tcp_port
                )
                self._writer.write(encode_greeting(CLIENT_VERSION))
                await self._writer.drain()
                greeting = await self._reader.readexactly(GREETING_SIZE)
            self._node_version = decode_greeting(greeting)
            _LOGGER.debug(
                "Connected to node %s, version %s", self._host, self._node_version
            )

            handle = signed32(await self._call("open", self._com_port - 1, _OPEN_FLAGS))
            if handle < 0:
                raise NodeCallError(f"Node refused to open COM port {self._com_port}")
            self._handle = handle

            await self._call("tcflush", handle, _TCIFLUSH)
            await self._call("ioctl", handle, Int64(_IOCTL_RS485))
            await self._set_termios(termios)
        except asyncio.IncompleteReadError as err:
            await self.abort()
            raise NodeError("Node closed the connection during the greeting") from err
        except TimeoutError as err:
            await self.abort()
            raise NodeError(f"Timeout connecting to node {self._host}") from err
        except BaseException:
            await self.abort()
            raise

    async def configure(self, settings: SerialSettings) -> None:
        """Apply new settings to the open port."""
        await self._set_termios(settings.termios())

    async def _set_termios(self, termios: Termios) -> None:
        result = await self._call(
            "tcsetattr",
            termios.iflag,
            termios.oflag,
            termios.cflag,
            termios.lflag,
            termios.line,
            termios.cc,
            termios.ispeed,
            termios.ospeed,
            self._require_handle(),
            _TCSANOW,
        )
        if signed32(result) != 0:
            raise NodeCallError("Node rejected the serial port settings")

    async def read(self) -> bytes:
        """Return the bytes that arrived since the last call, possibly none."""
        reply = await self._request("read", self._require_handle(), READ_SIZE)
        count = signed32(self._result(reply))
        if count <= 0:
            return b""
        if len(reply.fields) < 2 or not isinstance(reply.fields[1], bytes):
            raise NodeProtocolError("Reply to read carries no data")
        data = reply.fields[1]
        if len(data) != count:
            raise NodeProtocolError(
                f"Reply to read announces {count} bytes, carries {len(data)}"
            )
        return data

    async def write(self, data: bytes) -> None:
        """Send bytes to the port."""
        view = memoryview(data)
        while view:
            chunk = bytes(view[:_WRITE_SIZE])
            written = signed32(
                await self._call("write", self._require_handle(), len(chunk), chunk)
            )
            if written <= 0:
                raise NodeCallError("Node did not accept the data")
            view = view[written:]

    async def close(self) -> None:
        """Close the port and the connection."""
        if self._handle is not None and self._writer is not None:
            handle, self._handle = self._handle, None
            with suppress(OSError, TimeoutError):
                await self._call("close", handle)
        await self.abort()

    async def abort(self) -> None:
        """Drop the connection without closing the port first."""
        self._handle = None
        writer, self._writer, self._reader = self._writer, None, None
        if writer is None:
            return
        writer.close()
        with suppress(OSError, TimeoutError):
            async with asyncio.timeout(1):
                await writer.wait_closed()

    def _require_handle(self) -> int:
        if self._handle is None:
            raise NodeError("Port is not open")
        return self._handle

    @staticmethod
    def _result(reply: Message) -> int:
        if not reply.fields or isinstance(reply.fields[0], bytes):
            raise NodeProtocolError("Reply carries no result")
        return reply.fields[0]

    async def _call(self, name: str, *args: Field) -> int:
        """Send a call and return the result field of its reply."""
        return self._result(await self._request(name, *args))

    async def _request(self, name: str, *args: Field) -> Message:
        """Send a call and wait for its reply."""
        async with self._lock:
            reader, writer = self._reader, self._writer
            if reader is None or writer is None:
                raise NodeError("Not connected to the node")
            try:
                async with asyncio.timeout(self._call_timeout):
                    writer.write(encode_message(Message(name, KIND_CALL, args)))
                    await writer.drain()
                    while not self._pending:
                        data = await reader.read(4096)
                        if not data:
                            raise NodeError("Node closed the connection")
                        self._pending = self._decoder.feed(data)
            except TimeoutError as err:
                raise NodeError(f"Node did not answer the {name} call") from err
            except NodeError:
                raise
            except OSError as err:
                raise NodeError(f"Connection to the node failed: {err}") from err
            reply = self._pending.pop(0)
            if reply.kind != KIND_REPLY:
                raise NodeProtocolError(f"Expected a reply, got kind {reply.kind}")
            return reply
