"""Tests for the serialx URI scheme."""

from __future__ import annotations

import asyncio

import pytest
import serialx
from serialx.common import UnknownUriScheme, get_uri_handler

from custom_components.mygekko_node.transport import (
    NodeSerialTransport,
    build_url,
    parse_url,
    register,
    unregister,
)

from . import captured
from .fake_node import FakeNode


def test_parse_url() -> None:
    """Port and COM port have defaults."""
    assert parse_url("mygekko-node://192.0.2.10") == ("192.0.2.10", 6001, 1)
    assert parse_url("mygekko-node://node.example:7001/?com=3") == (
        "node.example",
        7001,
        3,
    )


@pytest.mark.parametrize(
    ("parts", "url"),
    [
        (("192.0.2.10", 6001, 1), "mygekko-node://192.0.2.10?com=1"),
        (("node.example", 7001, 3), "mygekko-node://node.example:7001?com=3"),
        (("2001:db8::10", 6001, 2), "mygekko-node://[2001:db8::10]?com=2"),
    ],
)
def test_build_url(parts: tuple[str, int, int], url: str) -> None:
    """A port has one spelling, and it parses back to the same parts."""
    assert build_url(*parts) == url
    assert parse_url(url) == parts


@pytest.mark.parametrize(
    "url",
    [
        "socket://192.0.2.10:6001",
        "mygekko-node://",
        "mygekko-node://192.0.2.10/path",
        "mygekko-node://192.0.2.10?com=0",
        "mygekko-node://192.0.2.10?com=one",
        "mygekko-node://192.0.2.10?baud=9600",
    ],
)
def test_parse_url_rejects(url: str) -> None:
    """Addresses that mean something else are refused."""
    with pytest.raises(ValueError):
        parse_url(url)


def test_register_and_unregister() -> None:
    """The scheme exists only between register and unregister."""
    register()
    register()
    assert get_uri_handler("mygekko-node://host").async_transport_cls is (
        NodeSerialTransport
    )
    unregister()
    unregister()
    with pytest.raises(UnknownUriScheme):
        get_uri_handler("mygekko-node://host")


async def test_reads_lines_like_any_serial_port(node: FakeNode, scheme: None) -> None:
    """Serialx hands out the lines the device sends."""
    node.feed(captured.TELEGRAM * 3)
    reader, writer = await serialx.open_serial_connection(node.url, baudrate=9600)

    async with asyncio.timeout(5):
        lines = [await reader.readline() for _ in range(3)]
    assert lines == [captured.TELEGRAM] * 3

    # Data that arrives later is picked up by polling.
    node.feed(captured.TELEGRAM)
    async with asyncio.timeout(5):
        assert await reader.readline() == captured.TELEGRAM

    writer.close()
    await writer.wait_closed()
    assert node.call_names[:4] == ["open", "tcflush", "ioctl", "tcsetattr"]
    assert node.call_names[-1] == "close"


async def test_write_and_reconfigure(node: FakeNode, scheme: None) -> None:
    """Written data reaches the device, new settings reach the node."""
    reader, writer = await serialx.open_serial_connection(node.url, baudrate=9600)

    writer.write(captured.WRITTEN)
    async with asyncio.timeout(5):
        await writer.drain()
        await writer.transport.flush()
    assert node.written == captured.WRITTEN

    await writer.transport.reconfigure_port(baudrate=19200)
    assert node.call_names.count("tcsetattr") == 2
    assert node.calls[-1].fields[2] & 0o10017 == 0o16

    writer.close()
    await writer.wait_closed()
    assert reader.at_eof()


async def test_queued_data_is_sent_before_closing(node: FakeNode, scheme: None) -> None:
    """Closing right after a write does not lose the data."""
    _, writer = await serialx.open_serial_connection(node.url, baudrate=9600)
    writer.write(captured.WRITTEN)
    writer.close()
    async with asyncio.timeout(5):
        await writer.wait_closed()
    assert node.written == captured.WRITTEN
    assert node.call_names[-1] == "close"


async def test_lost_node_fails_the_reader(node: FakeNode, scheme: None) -> None:
    """A reader waiting for data gets an OSError when the node goes away."""
    reader, writer = await serialx.open_serial_connection(node.url, baudrate=9600)
    node.drop_connections()
    with pytest.raises(OSError):
        async with asyncio.timeout(5):
            await reader.readline()
    # asyncio reports the reason for the lost connection once more on close.
    writer.close()
    with pytest.raises(OSError):
        await writer.wait_closed()


async def test_abort_drops_the_connection(node: FakeNode, scheme: None) -> None:
    """Abort ends the transport without a close call."""
    _, writer = await serialx.open_serial_connection(node.url, baudrate=9600)
    writer.transport.abort()
    async with asyncio.timeout(5):
        await writer.wait_closed()
    assert "close" not in node.call_names


async def test_unsupported_settings_fail_to_open(node: FakeNode, scheme: None) -> None:
    """Settings the node cannot take are refused before connecting."""
    with pytest.raises(serialx.UnsupportedSetting):
        await serialx.open_serial_connection(node.url, baudrate=12345)
    assert node.connections == 0


async def test_open_fails_when_the_node_refuses(node: FakeNode, scheme: None) -> None:
    """A refused port raises an OSError, as a missing device would."""
    node.port_count = 0
    with pytest.raises(OSError):
        await serialx.open_serial_connection(node.url, baudrate=9600)


async def test_blocking_interface(node: FakeNode, scheme: None) -> None:
    """The blocking interface of serialx works as well."""
    node.feed(captured.TELEGRAM)

    def use_port() -> bytes:
        with serialx.serial_for_url(node.url, baudrate=9600, read_timeout=5) as port:
            port.write(captured.WRITTEN)
            return port.readexactly(len(captured.TELEGRAM))

    assert await asyncio.to_thread(use_port) == captured.TELEGRAM
    assert node.written == captured.WRITTEN
    assert node.call_names[-1] == "close"
