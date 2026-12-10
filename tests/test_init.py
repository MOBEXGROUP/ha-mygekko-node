"""Tests for the Home Assistant side."""

from __future__ import annotations

import asyncio

from homeassistant.config_entries import SOURCE_USER, ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.setup import async_setup_component
import pytest
from pytest_homeassistant.common import MockConfigEntry
from serialx.common import UnknownUriScheme, get_uri_handler

from custom_components.mygekko_node.const import DOMAIN
from custom_components.mygekko_node.transport import NodeSerialTransport

from . import captured
from .fake_node import FakeNode


async def test_config_flow_creates_the_single_entry(hass: HomeAssistant) -> None:
    """The flow has one confirmation step and allows one entry."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "user"

    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "myGEKKO Node"
    await hass.async_block_till_done()

    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "single_instance_allowed"


async def test_scheme_exists_while_the_entry_is_loaded(hass: HomeAssistant) -> None:
    """Setting up registers the scheme, unloading removes it."""
    entry = MockConfigEntry(domain=DOMAIN)
    entry.add_to_hass(hass)

    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.LOADED
    handler = get_uri_handler("mygekko-node://192.0.2.10")
    assert handler.async_transport_cls is NodeSerialTransport

    assert await hass.config_entries.async_unload(entry.entry_id)
    with pytest.raises(UnknownUriScheme):
        get_uri_handler("mygekko-node://192.0.2.10")


async def test_serial_sensor_of_home_assistant_reads_from_a_node(
    hass: HomeAssistant, node: FakeNode
) -> None:
    """The built-in serial sensor takes the address like a device path."""
    entry = MockConfigEntry(domain=DOMAIN)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)

    node.feed(captured.TELEGRAM)
    assert await async_setup_component(
        hass,
        "sensor",
        {"sensor": {"platform": "serial", "name": "Port", "serial_port": node.url}},
    )
    await hass.async_block_till_done()

    expected = captured.TELEGRAM.decode().strip()
    async with asyncio.timeout(5):
        while (state := hass.states.get("sensor.port")) is None or (
            state.state != expected
        ):
            await asyncio.sleep(0.05)
    assert node.call_names[:4] == ["open", "tcflush", "ioctl", "tcsetattr"]
