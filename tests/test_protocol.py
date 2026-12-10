"""Tests for the wire format."""

from __future__ import annotations

import pytest

from custom_components.mygekko_node.node.errors import NodeProtocolError
from custom_components.mygekko_node.node.protocol import (
    KIND_CALL,
    KIND_REPLY,
    Int64,
    Message,
    MessageDecoder,
    decode_greeting,
    encode_greeting,
    encode_message,
    signed32,
)

from . import captured


@pytest.mark.parametrize("raw", captured.CALLS + captured.REPLIES)
def test_captured_messages_survive_a_round_trip(raw: bytes) -> None:
    """Decoding and encoding a captured message gives the same bytes."""
    (message,) = MessageDecoder().feed(raw)
    assert encode_message(message) == raw


def test_decodes_a_call() -> None:
    """A call carries its name and arguments."""
    (message,) = MessageDecoder().feed(captured.IOCTL)
    assert message == Message("ioctl", KIND_CALL, (10, Int64(0x542F)))
    assert isinstance(message.fields[1], Int64)


def test_decodes_a_reply_with_data() -> None:
    """A reply has no name and carries the result and the data."""
    (message,) = MessageDecoder().feed(captured.REPLY_READ_DATA)
    assert message == Message("", KIND_REPLY, (6, b"1;003."))


def test_decoder_waits_for_the_rest_of_a_message() -> None:
    """Messages may arrive in pieces and several at once."""
    decoder = MessageDecoder()
    stream = captured.REPLY_READ_DATA + captured.REPLY_READ_EMPTY
    assert decoder.feed(stream[:7]) == []
    assert decoder.feed(stream[7:30]) == [Message("", KIND_REPLY, (6, b"1;003."))]
    assert decoder.feed(stream[30:]) == [Message("", KIND_REPLY, (0xFFFFFFFF, b"\x00"))]


@pytest.mark.parametrize(
    "raw",
    [
        b"\x00\x0c\x07\x00\x00\x00\x00",
        b"\x00\x0b\x08\x00\x00\x00\x00",
        b"\x00\x0b\x07\x00\x00\x00\x00\x07\x00\x00\x00\x01\x09",
        b"\x00\x0b\x07\x00\x00\xff\xff",
    ],
)
def test_decoder_rejects_what_it_does_not_know(raw: bytes) -> None:
    """Unknown bytes end in an error instead of a guess."""
    with pytest.raises(NodeProtocolError):
        MessageDecoder().feed(raw)


def test_greeting() -> None:
    """The version string sits NUL terminated in 19 bytes."""
    greeting = encode_greeting("764809")
    assert len(greeting) == 19
    assert decode_greeting(greeting) == "764809"
    # Bytes behind the terminator are not part of the version.
    assert (
        decode_greeting(b"643611\x00\x00\xb8\x23\xd0\x74\x50\xd4\xcf\x73\x10\xd9\xcf")
        == "643611"
    )


def test_signed32() -> None:
    """Results are signed."""
    assert signed32(0xFFFFFFFF) == -1
    assert signed32(10) == 10
