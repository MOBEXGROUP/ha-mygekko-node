"""Tests for the client of a NODE port."""

from __future__ import annotations

import pytest

from custom_components.mygekko_node.node import (
    NodeCallError,
    NodeError,
    NodeInfo,
    NodePort,
    SerialSettings,
    inspect_node,
    read_version,
)
from custom_components.mygekko_node.node.protocol import (
    Message,
    MessageDecoder,
    encode_message,
)

from . import captured
from .fake_node import NODE_VERSION, FakeNode


def _port(node: FakeNode, **kwargs: float) -> NodePort:
    return NodePort("127.0.0.1", node.tcp_port, **kwargs)


def _encoded(calls: list[Message]) -> list[bytes]:
    return [encode_message(call) for call in calls]


async def test_sends_the_same_bytes_as_a_controller(node: FakeNode) -> None:
    """Opening, writing, reading and closing equal the captured session."""
    port = _port(node)
    await port.open(SerialSettings())
    await port.write(captured.WRITTEN)
    await port.read()
    await port.close()

    assert _encoded(node.calls) == list(captured.CALLS)
    assert node.client_version == "764809"
    assert port.node_version == NODE_VERSION
    assert node.written == captured.WRITTEN


async def test_read_returns_what_the_device_sent(node: FakeNode) -> None:
    """Data comes in pieces of at most 255 bytes; silence is an empty result."""
    port = _port(node)
    await port.open(SerialSettings())
    assert await port.read() == b""

    node.feed(captured.TELEGRAM * 5)
    received = bytearray()
    while chunk := await port.read():
        assert len(chunk) <= 255
        received += chunk
    assert received == captured.TELEGRAM * 5
    await port.close()


async def test_write_splits_long_data(node: FakeNode) -> None:
    """Long data goes out in several calls."""
    port = _port(node)
    await port.open(SerialSettings())
    data = bytes(range(256)) * 3
    await port.write(data)
    await port.close()

    assert node.written == data
    assert node.call_names.count("write") == 4


async def test_second_com_port(node: FakeNode) -> None:
    """COM port 2 is opened as index 1."""
    port = NodePort("127.0.0.1", node.tcp_port, com_port=2)
    await port.open(SerialSettings())
    await port.close()

    (expected,) = MessageDecoder().feed(captured.OPEN)
    assert node.calls[0] == Message("open", expected.kind, (1, expected.fields[1]))


async def test_open_fails_when_the_node_refuses(node: FakeNode) -> None:
    """A negative handle is an error and ends the connection."""
    node.port_count = 0
    port = _port(node)
    with pytest.raises(NodeCallError):
        await port.open(SerialSettings())
    assert not port.is_open


async def test_open_fails_without_a_node(socket_enabled: None) -> None:
    """Nothing listening is reported as an error of the node."""
    stopped = FakeNode()
    await stopped.start()
    tcp_port = stopped.tcp_port
    await stopped.stop()

    port = NodePort("127.0.0.1", tcp_port, connect_timeout=1)
    with pytest.raises(OSError):
        await port.open(SerialSettings())


async def test_lost_connection_is_an_error(node: FakeNode) -> None:
    """A node that goes away fails the next call."""
    port = _port(node, call_timeout=1)
    await port.open(SerialSettings())
    node.drop_connections()
    with pytest.raises(NodeError):
        await port.read()
    await port.abort()


async def test_version_is_read_without_touching_a_port(node: FakeNode) -> None:
    """The greeting carries the version; no call is sent."""
    assert await read_version("127.0.0.1", node.tcp_port) == NODE_VERSION
    assert node.calls == []


async def test_inspecting_finds_the_com_ports(node: FakeNode) -> None:
    """Ports that open are reported; each is closed again at once."""
    node.port_count = 3
    info = await inspect_node("127.0.0.1", node.tcp_port, limit=5)

    assert info == NodeInfo(version=NODE_VERSION, com_ports=(1, 2, 3))
    assert node.call_names == ["open", "close"] * 3 + ["open"] * 2
    opened = [call.fields[0] for call in node.calls if call.name == "open"]
    assert opened == [0, 1, 2, 3, 4]
    (expected,) = MessageDecoder().feed(captured.OPEN)
    assert {call.fields[1] for call in node.calls if call.name == "open"} == {
        expected.fields[1]
    }


async def test_inspecting_fails_without_a_node(socket_enabled: None) -> None:
    """Nothing listening is an error, not a node without ports."""
    stopped = FakeNode()
    await stopped.start()
    tcp_port = stopped.tcp_port
    await stopped.stop()

    with pytest.raises(OSError):
        await inspect_node("127.0.0.1", tcp_port, connect_timeout=1)


def test_com_ports_start_at_one() -> None:
    """There is no COM port 0."""
    with pytest.raises(ValueError, match="numbered from 1"):
        NodePort("127.0.0.1", com_port=0)
