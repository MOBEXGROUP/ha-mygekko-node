"""Serial ports of a myGEKKO NODE as a serialx URI scheme.

After :func:`register`, ``mygekko-node://host[:port][?com=N]`` opens like any
other serial port::

    reader, writer = await serialx.open_serial_connection(
        "mygekko-node://192.0.2.10?com=1", baudrate=9600
    )
"""

from __future__ import annotations

import asyncio
from collections import deque
from collections.abc import Buffer, Callable, Coroutine
import errno
import logging
import threading
import time
from typing import Any
import urllib.parse

from serialx import (
    BaseSerial,
    BaseSerialTransport,
    ModemPins,
    Parity as SerialxParity,
    StopBits,
    UnsupportedSetting,
    register_uri_handler,
)
from serialx.common import PortSettingsUpdate

from .node import (
    DEFAULT_CONNECT_TIMEOUT,
    DEFAULT_TCP_PORT,
    NodePort,
    Parity,
    SerialSettings,
    UnsupportedSettingError,
)

_LOGGER = logging.getLogger(__name__)

SCHEME = "mygekko-node://"

# Pause between two reads while the port is silent.
POLL_INTERVAL = 0.1

_WRITE_HIGH_WATER = 64 * 1024
_WRITE_LOW_WATER = 16 * 1024

_PARITIES = {
    SerialxParity.NONE: Parity.NONE,
    SerialxParity.EVEN: Parity.EVEN,
    SerialxParity.ODD: Parity.ODD,
}
_STOP_BITS = {StopBits.ONE: 1, StopBits.TWO: 2}


def parse_url(url: str) -> tuple[str, int, int]:
    """Split a ``mygekko-node://`` URL into host, TCP port and COM port."""
    parsed = urllib.parse.urlsplit(url)
    if f"{parsed.scheme}://" != SCHEME or parsed.hostname is None:
        raise ValueError(f"Expected {SCHEME}host[:port][?com=N], got {url!r}")
    if parsed.path not in ("", "/"):
        raise ValueError(f"Unexpected path in {url!r}")

    query = urllib.parse.parse_qs(parsed.query, strict_parsing=bool(parsed.query))
    unknown = query.keys() - {"com"}
    if unknown:
        raise ValueError(f"Unknown parameters in {url!r}: {sorted(unknown)}")
    try:
        com_port = int(query.get("com", ["1"])[-1])
    except ValueError as err:
        raise ValueError(f"COM port in {url!r} is not a number") from err
    if com_port < 1:
        raise ValueError(f"COM ports are numbered from 1, got {com_port}")

    return parsed.hostname, parsed.port or DEFAULT_TCP_PORT, com_port


def build_url(host: str, tcp_port: int = DEFAULT_TCP_PORT, com_port: int = 1) -> str:
    """Return the ``mygekko-node://`` URL of a COM port, always spelled the same."""
    netloc = f"[{host}]" if ":" in host else host
    if tcp_port != DEFAULT_TCP_PORT:
        netloc = f"{netloc}:{tcp_port}"
    return f"{SCHEME}{netloc}?com={com_port}"


def _settings(serial: BaseSerial) -> SerialSettings:
    """Translate the settings serialx keeps for a port."""
    if serial.parity not in _PARITIES:
        raise UnsupportedSetting(f"Unsupported parity {serial.parity!r}")
    if serial.stopbits not in _STOP_BITS:
        raise UnsupportedSetting(f"Unsupported stop bits {serial.stopbits!r}")
    settings = SerialSettings(
        baudrate=serial.baudrate,
        byte_size=serial.byte_size,
        parity=_PARITIES[serial.parity],
        stop_bits=_STOP_BITS[serial.stopbits],
        xonxoff=serial._xonxoff,  # noqa: SLF001
        rtscts=serial._rtscts,  # noqa: SLF001
    )
    try:
        settings.termios()
    except UnsupportedSettingError as err:
        raise UnsupportedSetting(str(err)) from err
    return settings


class _LoopThread:
    """An event loop in a thread, for the blocking interface."""

    def __init__(self) -> None:
        self._loop = asyncio.new_event_loop()
        self._thread = threading.Thread(
            target=self._loop.run_forever, name="mygekko-node", daemon=True
        )
        self._thread.start()

    def run[T](self, coro: Coroutine[Any, Any, T], timeout: float | None = None) -> T:
        return asyncio.run_coroutine_threadsafe(coro, self._loop).result(timeout)

    def stop(self) -> None:
        self._loop.call_soon_threadsafe(self._loop.stop)
        self._thread.join()
        self._loop.close()


class NodeSerial(BaseSerial):
    """Blocking serial interface to a port of a node."""

    def __init__(
        self,
        *args: Any,
        connect_timeout: float | None = DEFAULT_CONNECT_TIMEOUT,
        **kwargs: Any,
    ) -> None:
        """Parse the URL; :meth:`open` connects."""
        super().__init__(*args, **kwargs)
        self._host, self._tcp_port, self._com_port = parse_url(str(self._path))
        self._connect_timeout = connect_timeout
        self._node_port: NodePort | None = None
        self._runner: _LoopThread | None = None
        self._unread = bytearray()

    @property
    def connect_timeout(self) -> float | None:
        """Get the connection timeout in seconds."""
        return self._connect_timeout

    def new_node_port(self) -> NodePort:
        """Create the client for the port this object describes."""
        return NodePort(
            self._host,
            self._tcp_port,
            com_port=self._com_port,
            connect_timeout=self._connect_timeout,
        )

    def _open(self) -> None:
        settings = _settings(self)
        self._runner = _LoopThread()
        self._node_port = self.new_node_port()
        self._runner.run(self._node_port.open(settings))

    @property
    def is_open(self) -> bool:
        """Check if the serial port is open."""
        return self._node_port is not None

    def _reconfigure_port(self, update: PortSettingsUpdate) -> None:
        settings = _settings(self)
        if self._node_port is not None and self._runner is not None:
            self._runner.run(self._node_port.configure(settings))

    def _set_modem_pins(self, modem_pins: ModemPins) -> None:
        pass

    def _get_modem_pins(self) -> ModemPins:
        return ModemPins()

    def num_unread_bytes(self) -> int:
        """Return the number of bytes waiting to be read."""
        return len(self._unread)

    def num_unwritten_bytes(self) -> int:
        """Return the number of bytes waiting to be written."""
        return 0

    def _reset_read_buffer(self) -> None:
        self._unread.clear()
        if self._node_port is None or self._runner is None:
            return
        while self._runner.run(self._node_port.read()):
            pass

    def _reset_write_buffer(self) -> None:
        pass

    def _flush(self) -> None:
        pass

    def _write(self, data: Buffer, *, timeout: float | None) -> int:
        assert self._node_port is not None
        assert self._runner is not None
        raw = bytes(data)
        self._runner.run(self._node_port.write(raw), timeout)
        return len(raw)

    def _readinto(self, b: Buffer, *, timeout: float | None) -> int:
        assert self._node_port is not None
        assert self._runner is not None
        target = memoryview(b).cast("B")
        deadline = None if timeout is None else time.monotonic() + timeout
        while not self._unread:
            try:
                self._unread += self._runner.run(self._node_port.read())
            except OSError as err:
                self._mark_broken(err)
                self._check_broken()
            if self._unread:
                break
            if deadline is not None and time.monotonic() >= deadline:
                return 0
            time.sleep(POLL_INTERVAL)
        count = min(len(target), len(self._unread))
        target[:count] = self._unread[:count]
        del self._unread[:count]
        return count

    def _close(self) -> None:
        node_port, self._node_port = self._node_port, None
        runner, self._runner = self._runner, None
        if runner is None:
            return
        try:
            if node_port is not None:
                runner.run(node_port.close())
        finally:
            runner.stop()


class NodeSerialTransport(BaseSerialTransport):
    """Serial transport to a port of a node."""

    transport_name = "mygekko-node"

    def __init__(
        self, loop: asyncio.AbstractEventLoop, protocol: asyncio.Protocol
    ) -> None:
        """Initialize the transport."""
        super().__init__(loop, protocol)
        self._node_port: NodePort | None = None
        self._worker: asyncio.Task[None] | None = None
        self._wakeup = asyncio.Event()
        self._drained = asyncio.Event()
        self._drained.set()
        self._write_queue: deque[bytes] = deque()
        self._write_size = 0
        self._write_high = _WRITE_HIGH_WATER
        self._write_low = _WRITE_LOW_WATER
        self._protocol_paused = False
        self._reading_paused = False
        self._cleanup: set[asyncio.Task[None]] = set()

    async def _connect(  # type: ignore[override]
        self,
        *,
        path: str,
        baudrate: int,
        parity: SerialxParity = SerialxParity.NONE,
        stopbits: StopBits | float = StopBits.ONE,
        xonxoff: bool = False,
        rtscts: bool = False,
        byte_size: int = 8,
        connect_timeout: float | None = DEFAULT_CONNECT_TIMEOUT,
        **kwargs: Any,
    ) -> None:
        serial = NodeSerial(
            path=path,
            baudrate=baudrate,
            parity=parity,
            stopbits=stopbits,
            xonxoff=xonxoff,
            rtscts=rtscts,
            byte_size=byte_size,
            connect_timeout=connect_timeout,
        )
        self._serial = serial
        self._extra["serial"] = serial

        node_port = serial.new_node_port()
        await node_port.open(_settings(serial))

        if self._connection_lost_called:
            await node_port.close()
            return

        self._node_port = node_port
        self._call_protocol_connection_made()
        self._worker = self._loop.create_task(self._run(node_port))

    async def _run(self, node_port: NodePort) -> None:
        """Carry out writes and poll the port for data until closed."""
        error: Exception | None = None
        try:
            while True:
                if self._write_queue:
                    data = self._write_queue.popleft()
                    await node_port.write(data)
                    self._written(len(data))
                    continue
                if self._closing:
                    break
                self._wakeup.clear()
                if self._reading_paused:
                    await self._wakeup.wait()
                    continue
                data = await node_port.read()
                if data:
                    self._protocol.data_received(data)
                    continue
                try:
                    async with asyncio.timeout(POLL_INTERVAL):
                        await self._wakeup.wait()
                except TimeoutError:
                    pass
        except Exception as err:  # noqa: BLE001
            error = err

        if error is None:
            await node_port.close()
        else:
            await node_port.abort()
        self._finish(error)

    def _written(self, count: int) -> None:
        self._write_size -= count
        if not self._write_queue:
            self._drained.set()
        if self._protocol_paused and self._write_size <= self._write_low:
            self._protocol_paused = False
            self._protocol.resume_writing()

    def _finish(self, exc: Exception | None) -> None:
        """Report the end of the connection to the protocol."""
        if self._connection_lost_called:
            return
        self._closing = True
        self._node_port = None
        self._write_queue.clear()
        self._write_size = 0
        self._drained.set()
        if not self._user_initiated_close:
            self._mark_broken(
                exc
                if exc is not None
                else OSError(errno.EIO, "connection to the node was lost")
            )
        self._call_protocol_connection_lost(exc)

    def write(self, data: bytes | bytearray | memoryview) -> None:
        """Queue data for the port."""
        self._check_broken()
        if self._closing:
            return
        raw = bytes(data)
        if not raw:
            return
        self._write_queue.append(raw)
        self._write_size += len(raw)
        self._drained.clear()
        self._wakeup.set()
        if not self._protocol_paused and self._write_size > self._write_high:
            self._protocol_paused = True
            self._protocol.pause_writing()

    def pause_reading(self) -> None:
        """Stop polling the port for data."""
        self._reading_paused = True

    def resume_reading(self) -> None:
        """Poll the port for data again."""
        self._reading_paused = False
        self._wakeup.set()

    def is_reading(self) -> bool:
        """Return whether the port is polled for data."""
        return not self._closing and not self._reading_paused

    def abort(self) -> None:
        """Drop the connection immediately."""
        if self._connection_lost_called:
            return
        self._closing = True
        self._mark_user_closed()
        # The worker may not have run yet, so nothing is left to it here.
        if self._worker is not None:
            self._worker.cancel()
        if self._node_port is not None:
            task = self._loop.create_task(self._node_port.abort())
            self._cleanup.add(task)
            task.add_done_callback(self._cleanup.discard)
        self._finish(None)

    def close(self) -> None:
        """Send what is queued, then close the port and the connection."""
        if self._connection_lost_called:
            return
        self._closing = True
        self._mark_user_closed()
        self._arm_close_timeout()
        if self._worker is not None and not self._worker.done():
            self._wakeup.set()
        else:
            self._finish(None)

    async def _flush(self) -> None:
        await self._drained.wait()

    async def _get_modem_pins(self) -> ModemPins:
        return ModemPins()

    async def _set_modem_pins(self, modem_pins: ModemPins) -> None:
        pass

    def get_write_buffer_size(self) -> int:
        """Get the number of bytes currently in the write buffer."""
        return self._write_size

    def get_write_buffer_limits(self) -> tuple[int, int]:
        """Get the write buffer low and high water marks."""
        return (self._write_low, self._write_high)

    def set_write_buffer_limits(
        self, high: int | None = None, low: int | None = None
    ) -> None:
        """Set the write buffer low and high water marks."""
        if high is None:
            high = _WRITE_HIGH_WATER if low is None else 4 * low
        if low is None:
            low = high // 4
        if not high >= low >= 0:
            raise ValueError(f"high ({high}) must be >= low ({low}) must be >= 0")
        self._write_high = high
        self._write_low = low

    def can_write_eof(self) -> bool:
        """Return that a serial port has no end of file."""
        return False

    async def _reconfigure_port(self, update: PortSettingsUpdate) -> None:
        assert self._serial is not None
        settings = _settings(self._serial)
        if self._node_port is not None:
            await self._node_port.configure(settings)


_unregister: Callable[[], None] | None = None


def register() -> None:
    """Make the URI scheme known to serialx."""
    global _unregister  # noqa: PLW0603
    if _unregister is None:
        _unregister = register_uri_handler(
            scheme=SCHEME,
            unique_scheme=SCHEME,
            sync_cls=NodeSerial,
            async_transport_cls=NodeSerialTransport,
            connect_kwargs=frozenset({"connect_timeout"}),
        )


def unregister() -> None:
    """Remove the URI scheme from serialx."""
    global _unregister  # noqa: PLW0603
    if _unregister is not None:
        _unregister()
        _unregister = None
