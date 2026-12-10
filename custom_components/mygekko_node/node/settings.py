"""Serial port settings and their Linux ``termios`` encoding.

The node runs Linux and takes the settings as a ``termios`` structure, so the
values below are the Linux ones.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum


class Parity(StrEnum):
    """Parity of a serial port."""

    NONE = "N"
    EVEN = "E"
    ODD = "O"


class UnsupportedSettingError(ValueError):
    """The node cannot be set to this value."""


_BAUD_CODES = {
    50: 0o1,
    75: 0o2,
    110: 0o3,
    134: 0o4,
    150: 0o5,
    200: 0o6,
    300: 0o7,
    600: 0o10,
    1200: 0o11,
    1800: 0o12,
    2400: 0o13,
    4800: 0o14,
    9600: 0o15,
    19200: 0o16,
    38400: 0o17,
    57600: 0o10001,
    115200: 0o10002,
    230400: 0o10003,
    460800: 0o10004,
    500000: 0o10005,
    576000: 0o10006,
    921600: 0o10007,
    1000000: 0o10010,
}
_BYTE_SIZES = {5: 0o0, 6: 0o20, 7: 0o40, 8: 0o60}

_CSTOPB = 0o100
_CREAD = 0o200
_PARENB = 0o400
_PARODD = 0o1000
_CLOCAL = 0o4000
_CRTSCTS = 0o20000000000

_IXON = 0o2000
_IXOFF = 0o10000

_NCCS = 32
_VMIN = 6


@dataclass(frozen=True, slots=True)
class Termios:
    """The ``termios`` fields the node expects."""

    iflag: int
    oflag: int
    cflag: int
    lflag: int
    line: int
    cc: bytes
    ispeed: int
    ospeed: int


@dataclass(frozen=True, slots=True)
class SerialSettings:
    """Settings of a serial port."""

    baudrate: int = 9600
    byte_size: int = 8
    parity: Parity = Parity.NONE
    stop_bits: int = 1
    xonxoff: bool = False
    rtscts: bool = False

    def termios(self) -> Termios:
        """Encode the settings for a raw, non canonical port."""
        if self.baudrate not in _BAUD_CODES:
            raise UnsupportedSettingError(f"Unsupported baud rate {self.baudrate}")
        if self.byte_size not in _BYTE_SIZES:
            raise UnsupportedSettingError(f"Unsupported byte size {self.byte_size}")
        if self.stop_bits not in (1, 2):
            raise UnsupportedSettingError(f"Unsupported stop bits {self.stop_bits}")

        cflag = _CLOCAL | _CREAD | _BYTE_SIZES[self.byte_size]
        cflag |= _BAUD_CODES[self.baudrate]
        if self.stop_bits == 2:
            cflag |= _CSTOPB
        if self.parity is not Parity.NONE:
            cflag |= _PARENB
        if self.parity is Parity.ODD:
            cflag |= _PARODD
        if self.rtscts:
            cflag |= _CRTSCTS

        cc = bytearray(_NCCS)
        cc[_VMIN] = 1

        return Termios(
            iflag=(_IXON | _IXOFF) if self.xonxoff else 0,
            oflag=0,
            cflag=cflag,
            lflag=0,
            line=0,
            cc=bytes(cc),
            # The speed is part of cflag; the controller leaves these at zero.
            ispeed=0,
            ospeed=0,
        )
