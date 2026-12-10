"""Tests for the serial settings."""

from __future__ import annotations

import pytest

from custom_components.mygekko_node.node import (
    Parity,
    SerialSettings,
    UnsupportedSettingError,
)
from custom_components.mygekko_node.node.protocol import MessageDecoder

from . import captured


def test_9600_8n1_matches_the_controller() -> None:
    """The encoding equals what a controller sent for 9600 baud, 8N1."""
    (call,) = MessageDecoder().feed(captured.TCSETATTR)
    termios = SerialSettings().termios()
    assert (
        termios.iflag,
        termios.oflag,
        termios.cflag,
        termios.lflag,
        termios.line,
        termios.cc,
        termios.ispeed,
        termios.ospeed,
    ) == call.fields[:8]


def test_other_settings_change_the_flags() -> None:
    """Parity, stop bits and flow control set their Linux flags."""
    termios = SerialSettings(
        baudrate=19200,
        byte_size=7,
        parity=Parity.ODD,
        stop_bits=2,
        xonxoff=True,
        rtscts=True,
    ).termios()
    assert (
        termios.cflag
        == 0o20000000000 | 0o4000 | 0o1000 | 0o400 | 0o200 | 0o100 | 0o40 | 0o16
    )
    assert termios.iflag == 0o2000 | 0o10000


@pytest.mark.parametrize(
    "settings",
    [
        SerialSettings(baudrate=12345),
        SerialSettings(byte_size=9),
        SerialSettings(stop_bits=3),
    ],
)
def test_unsupported_settings(settings: SerialSettings) -> None:
    """Values the node cannot take are refused."""
    with pytest.raises(UnsupportedSettingError):
        settings.termios()
