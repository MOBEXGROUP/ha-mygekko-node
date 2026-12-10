"""Wire format of the serial service of a myGEKKO NODE.

The service listens on TCP port 6001 and offers remote calls that mirror the
POSIX serial API (``open``, ``tcsetattr``, ``read``, ``write``, ``close``).
The format below was derived from a capture of a controller talking to a NODE.

Greeting
    Both sides first send 19 bytes: an ASCII version string, NUL terminated,
    in a fixed buffer. The bytes behind the terminator are not initialised.

Message
    ``00 0b`` | name | kind | fields ... | ``01``

    * name: ``07`` + length (4 bytes, big endian) + ASCII characters. Replies
      carry an empty name.
    * kind: a 32 bit field, 0 for a call and 1 for a reply.
    * field: ``07`` + 4 bytes (32 bit), ``08`` + 8 bytes (64 bit) or
      ``0d`` + ``07`` + length (4 bytes) + that many bytes.
"""

from __future__ import annotations

from dataclasses import dataclass

from .errors import NodeProtocolError

GREETING_SIZE = 19

KIND_CALL = 0
KIND_REPLY = 1

_MAGIC = b"\x00\x0b"
_END = 0x01
_TYPE_INT32 = 0x07
_TYPE_INT64 = 0x08
_TYPE_BYTES = 0x0D

_MAX_NAME_LENGTH = 64
_MAX_BYTES_LENGTH = 1 << 20


class Int64(int):
    """An integer that travels as a 64 bit field."""


type Field = int | bytes


@dataclass(frozen=True, slots=True)
class Message:
    """A call to the node or its reply."""

    name: str
    kind: int
    fields: tuple[Field, ...]


def encode_greeting(version: str) -> bytes:
    """Build the greeting for a version string."""
    raw = version.encode("ascii")
    if len(raw) >= GREETING_SIZE:
        raise ValueError(f"Version {version!r} does not fit into the greeting")
    return raw.ljust(GREETING_SIZE, b"\x00")


def decode_greeting(data: bytes) -> str:
    """Return the version string of a greeting."""
    if len(data) != GREETING_SIZE:
        raise NodeProtocolError(f"Greeting has {len(data)} bytes")
    return data.split(b"\x00", 1)[0].decode("ascii", errors="replace")


def _int32(value: int) -> bytes:
    return bytes([_TYPE_INT32]) + (value & 0xFFFFFFFF).to_bytes(4, "big")


def encode_message(message: Message) -> bytes:
    """Serialise a message."""
    name = message.name.encode("ascii")
    out = bytearray(_MAGIC)
    out += _int32(len(name))
    out += name
    out += _int32(message.kind)
    for field in message.fields:
        if isinstance(field, bytes):
            out.append(_TYPE_BYTES)
            out += _int32(len(field))
            out += field
        elif isinstance(field, Int64):
            out.append(_TYPE_INT64)
            out += (field & 0xFFFFFFFFFFFFFFFF).to_bytes(8, "big")
        else:
            out += _int32(field)
    out.append(_END)
    return bytes(out)


class _IncompleteError(Exception):
    """More bytes are needed to finish the message."""


class _Reader:
    """Cursor over the bytes received so far."""

    def __init__(self, data: bytes | bytearray) -> None:
        self._data = data
        self.position = 0

    def take(self, count: int) -> bytes:
        end = self.position + count
        if end > len(self._data):
            raise _IncompleteError
        chunk = bytes(self._data[self.position : end])
        self.position = end
        return chunk

    def byte(self) -> int:
        return self.take(1)[0]

    def int32(self) -> int:
        marker = self.byte()
        if marker != _TYPE_INT32:
            raise NodeProtocolError(f"Expected a 32 bit field, got type {marker:#04x}")
        return int.from_bytes(self.take(4), "big")


def _parse(reader: _Reader) -> Message:
    magic = reader.take(len(_MAGIC))
    if magic != _MAGIC:
        raise NodeProtocolError(f"Message starts with {magic.hex()}")

    name_length = reader.int32()
    if name_length > _MAX_NAME_LENGTH:
        raise NodeProtocolError(f"Name of {name_length} bytes is too long")
    try:
        name = reader.take(name_length).decode("ascii")
    except UnicodeDecodeError as err:
        raise NodeProtocolError("Name is not ASCII") from err

    kind = reader.int32()
    fields: list[Field] = []
    while True:
        marker = reader.byte()
        if marker == _END:
            return Message(name, kind, tuple(fields))
        if marker == _TYPE_INT32:
            fields.append(int.from_bytes(reader.take(4), "big"))
        elif marker == _TYPE_INT64:
            fields.append(Int64(int.from_bytes(reader.take(8), "big")))
        elif marker == _TYPE_BYTES:
            length = reader.int32()
            if length > _MAX_BYTES_LENGTH:
                raise NodeProtocolError(f"Field of {length} bytes is too long")
            fields.append(reader.take(length))
        else:
            raise NodeProtocolError(f"Unknown field type {marker:#04x}")


class MessageDecoder:
    """Turn a byte stream into messages."""

    def __init__(self) -> None:
        """Start with an empty buffer."""
        self._buffer = bytearray()

    def feed(self, data: bytes) -> list[Message]:
        """Add received bytes and return the messages they complete."""
        self._buffer += data
        messages: list[Message] = []
        while self._buffer:
            reader = _Reader(self._buffer)
            try:
                message = _parse(reader)
            except _IncompleteError:
                break
            del self._buffer[: reader.position]
            messages.append(message)
        return messages


def signed32(value: int) -> int:
    """Read a 32 bit field as a signed number."""
    return value - (1 << 32) if value & 0x80000000 else value
