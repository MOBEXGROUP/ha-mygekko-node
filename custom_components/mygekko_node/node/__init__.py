"""Client for the serial service of a myGEKKO NODE.

This package knows nothing about Home Assistant or serialx, so that other
programs can use it as well.
"""

from .client import (
    DEFAULT_CONNECT_TIMEOUT,
    DEFAULT_TCP_PORT,
    MAX_COM_PORTS,
    NodeInfo,
    NodePort,
    inspect_node,
    read_version,
)
from .errors import NodeCallError, NodeError, NodeProtocolError
from .settings import Parity, SerialSettings, UnsupportedSettingError

__all__ = [
    "DEFAULT_CONNECT_TIMEOUT",
    "DEFAULT_TCP_PORT",
    "MAX_COM_PORTS",
    "NodeCallError",
    "NodeError",
    "NodeInfo",
    "NodePort",
    "NodeProtocolError",
    "Parity",
    "SerialSettings",
    "UnsupportedSettingError",
    "inspect_node",
    "read_version",
]
