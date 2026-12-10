"""Client for the serial service of a myGEKKO NODE.

This package knows nothing about Home Assistant or serialx, so that other
programs can use it as well.
"""

from .client import DEFAULT_CONNECT_TIMEOUT, DEFAULT_TCP_PORT, NodePort
from .errors import NodeCallError, NodeError, NodeProtocolError
from .settings import Parity, SerialSettings, UnsupportedSettingError

__all__ = [
    "DEFAULT_CONNECT_TIMEOUT",
    "DEFAULT_TCP_PORT",
    "NodeCallError",
    "NodeError",
    "NodePort",
    "NodeProtocolError",
    "Parity",
    "SerialSettings",
    "UnsupportedSettingError",
]
