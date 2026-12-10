"""Errors raised while talking to a myGEKKO NODE."""

from __future__ import annotations


class NodeError(OSError):
    """Talking to the node failed."""


class NodeProtocolError(NodeError):
    """The node sent something this client does not understand."""


class NodeCallError(NodeError):
    """The node answered a call with a failure."""
