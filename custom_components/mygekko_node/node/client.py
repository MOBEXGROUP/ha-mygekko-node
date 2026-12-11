"""Client for the serial service of a myGEKKO NODE."""

from __future__ import annotations

import asyncio
from contextlib import suppress
from dataclasses import dataclass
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

# COM ports :func:`inspect_node` tries; a NODE has far fewer.
MAX_COM_PORTS = 16

# A controller asks for this many bytes at once.
READ_SIZE = 255
_WRITE_SIZE = 255


class _Connection:
    """A connection to the serial service of a node."""

    def __init__(
        self,
        host: str,
        tcp_port: int,
        *,
        connect_timeout: float | None,
        call_timeout: float | None,
    ) -> None:
        """Describe the connection; :meth:`connect` opens it."""
        self.host = host
        self.node_version: str | None = None
        self._tcp_port = tcp_port
        self._connect_timeout = connect_timeout
        self._call_timeout = call_timeout
        self._reader: asyncio.StreamReader | None = None
        self._writer: asyncio.StreamWriter | None = None
        self._decoder = MessageDecoder()
        self._pending: list[Message] = []
        self._lock = asyncio.Lock()

    @property
    def is_connected(self) -> bool:
        """Return whether the connection is open."""
        return self._writer is not None

    async def connect(self) -> None:
        """Connect and exchange the greetings."""
        try:
            async with asyncio.timeout(self._connect_timeout):
                self._reader, self._writer = await asyncio.open_connection(
                    self.host, self._tcp_port
                )
                self._writer.write(encode_greeting(CLIENT_VERSION))
                await self._writer.drain()
                greeting = await self._reader.readexactly(GREETING_SIZE)
            self.node_version = decode_greeting(greeting)
            _LOGGER.debug(
                "Connected to node %s, version %s", self.host, self.node_version
            )
        except asyncio.IncompleteReadError as err:
            await self.close()
            raise NodeError("Node closed the connection during the greeting") from err
        except TimeoutError as err:
            await self.close()
            raise NodeError(f"Timeout connecting to node {self.host}") from err
        except BaseException:
            await self.close()
            raise

    async def close(self) -> None:
        """Drop the connection."""
        writer, self._writer, self._reader = self._writer, None, None
        if writer is None:
            return
        writer.close()
        with suppress(OSError, TimeoutError):
            async with asyncio.timeout(1):
                await writer.wait_closed()

    @staticmethod
    def result(reply: Message) -> int:
        """Return the result field of a reply."""
        if not reply.fields or isinstance(reply.fields[0], bytes):
            raise NodeProtocolError("Reply carries no result")
        return reply.fields[0]

    async def call(self, name: str, *args: Field) -> int:
        """Send a call and return the result field of its reply."""
        return self.result(await self.request(name, *args))

    async def request(self, name: str, *args: Field) -> Message:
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


@dataclass(frozen=True, slots=True)
class NodeInfo:
    """What a node tells about itself."""

    version: str
    """Version string from the greeting of the node."""
    com_ports: tuple[int, ...]
    """COM ports the node opens, numbered from 1."""


async def read_version(
    host: str,
    tcp_port: int = DEFAULT_TCP_PORT,
    *,
    connect_timeout: float | None = DEFAULT_CONNECT_TIMEOUT,
) -> str:
    """Return the version string of a node. No serial port is touched."""
    connection = _Connection(
        host, tcp_port, connect_timeout=connect_timeout, call_timeout=None
    )
    await connection.connect()
    await connection.close()
    assert connection.node_version is not None
    return connection.node_version


async def inspect_node(
    host: str,
    tcp_port: int = DEFAULT_TCP_PORT,
    *,
    limit: int = MAX_COM_PORTS,
    connect_timeout: float | None = DEFAULT_CONNECT_TIMEOUT,
    call_timeout: float | None = DEFAULT_CALL_TIMEOUT,
) -> NodeInfo:
    """Ask a node which COM ports it has.

    A node has no call that lists its ports. Each candidate is opened and
    closed again at once: nothing is read or written and the settings of the
    port stay as they are, so a reader that uses the port loses no data.
    """
    version = ""
    com_ports: list[int] = []
    for com_port in range(1, limit + 1):
        connection = _Connection(
            host, tcp_port, connect_timeout=connect_timeout, call_timeout=call_timeout
        )
        await connection.connect()
        try:
            assert connection.node_version is not None
            version = connection.node_version
            handle = signed32(await connection.call("open", com_port - 1, _OPEN_FLAGS))
            if handle >= 0:
                await connection.call("close", handle)
                com_ports.append(com_port)
        finally:
            await connection.close()
    return NodeInfo(version, tuple(com_ports))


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

        self._connection: _Connection | None = None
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
        connection = _Connection(
            self._host,
            self._tcp_port,
            connect_timeout=self._connect_timeout,
            call_timeout=self._call_timeout,
        )
        await connection.connect()
        self._connection = connection
        self._node_version = connection.node_version
        try:
            handle = signed32(await self._call("open", self._com_port - 1, _OPEN_FLAGS))
            if handle < 0:
                raise NodeCallError(f"Node refused to open COM port {self._com_port}")
            self._handle = handle

            await self._call("tcflush", handle, _TCIFLUSH)
            await self._call("ioctl", handle, Int64(_IOCTL_RS485))
            await self._set_termios(termios)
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
        count = signed32(_Connection.result(reply))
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
        if self._handle is not None and self._connection is not None:
            handle, self._handle = self._handle, None
            with suppress(OSError, TimeoutError):
                await self._call("close", handle)
        await self.abort()

    async def abort(self) -> None:
        """Drop the connection without closing the port first."""
        self._handle = None
        connection, self._connection = self._connection, None
        if connection is not None:
            await connection.close()

    def _require_handle(self) -> int:
        if self._handle is None:
            raise NodeError("Port is not open")
        return self._handle

    async def _call(self, name: str, *args: Field) -> int:
        """Send a call and return the result field of its reply."""
        return _Connection.result(await self._request(name, *args))

    async def _request(self, name: str, *args: Field) -> Message:
        """Send a call and wait for its reply."""
        if self._connection is None:
            raise NodeError("Not connected to the node")
        return await self._connection.request(name, *args)
