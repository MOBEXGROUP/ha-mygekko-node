"""Fixtures for the myGEKKO Node tests."""

from __future__ import annotations

from collections.abc import AsyncIterator, Iterator

import pytest

from custom_components.mygekko_node.transport import register, unregister

from .fake_node import FakeNode


@pytest.fixture
async def node(socket_enabled: None) -> AsyncIterator[FakeNode]:
    """Run a stand-in for a NODE."""
    fake = FakeNode()
    await fake.start()
    yield fake
    await fake.stop()


@pytest.fixture
def scheme() -> Iterator[None]:
    """Register the URI scheme for a test."""
    register()
    yield
    unregister()
