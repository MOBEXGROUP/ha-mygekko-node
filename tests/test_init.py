"""Tests for the Home Assistant side."""

from __future__ import annotations

import asyncio
from typing import Any

from homeassistant.components import usb
from homeassistant.config_entries import SOURCE_USER, ConfigEntryState
from homeassistant.const import CONF_HOST, CONF_PORT
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import device_registry as dr
from homeassistant.setup import async_setup_component
import pytest
from pytest_homeassistant.common import MockConfigEntry
from serialx.common import get_uri_handler

from custom_components.mygekko_node.const import CONF_COM_PORTS, DOMAIN
from custom_components.mygekko_node.transport import NodeSerialTransport

from . import captured
from .fake_node import NODE_VERSION, FakeNode


def _address(node: FakeNode) -> dict[str, Any]:
    return {CONF_HOST: node.host, CONF_PORT: node.tcp_port}


def _entry(node: FakeNode) -> MockConfigEntry:
    return MockConfigEntry(
        domain=DOMAIN,
        version=2,
        title="NODE 127.0.0.1",
        data={**_address(node), CONF_COM_PORTS: [1, 2]},
    )


async def _setup(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


async def _ports(hass: HomeAssistant) -> dict[str, usb.SerialDevice]:
    """Return what Home Assistant lists for the scheme of the integration."""
    return {
        port.device: port
        for port in await usb.async_scan_serial_ports(hass)
        if port.device.startswith("mygekko-node://")
    }


async def test_config_flow_finds_the_com_ports(
    hass: HomeAssistant, node: FakeNode
) -> None:
    """The address is all the user enters; the node tells its ports."""
    node.port_count = 3
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "user"

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], _address(node)
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "NODE 127.0.0.1"
    assert result["data"] == {**_address(node), CONF_COM_PORTS: [1, 2, 3]}
    assert "read" not in node.call_names
    assert "tcsetattr" not in node.call_names
    await hass.async_block_till_done()

    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], _address(node)
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"


async def test_config_flow_reports_what_is_wrong(
    hass: HomeAssistant, node: FakeNode
) -> None:
    """A wrong address or a node without ports keeps the form open."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    stopped = FakeNode()
    await stopped.start()
    unused_port = stopped.tcp_port
    await stopped.stop()

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_HOST: node.host, CONF_PORT: unused_port}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "cannot_connect"}

    node.port_count = 0
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], _address(node)
    )
    assert result["errors"] == {"base": "no_com_ports"}

    node.port_count = 1
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], _address(node)
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"][CONF_COM_PORTS] == [1]


async def test_reconfigure_looks_for_the_ports_again(
    hass: HomeAssistant, node: FakeNode
) -> None:
    """Reconfiguring updates address and ports of the entry."""
    entry = _entry(node)
    await _setup(hass, entry)
    node.port_count = 4

    result = await entry.start_reconfigure_flow(hass)
    assert result["step_id"] == "reconfigure"
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], _address(node)
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reconfigure_successful"
    await hass.async_block_till_done()

    assert entry.data[CONF_COM_PORTS] == [1, 2, 3, 4]
    assert entry.state is ConfigEntryState.LOADED
    assert len(await _ports(hass)) == 4


async def test_ports_of_a_node_are_listed_while_it_is_loaded(
    hass: HomeAssistant, node: FakeNode, device_registry: dr.DeviceRegistry
) -> None:
    """Home Assistant lists the COM ports and shows the node as a device."""
    entry = _entry(node)
    await _setup(hass, entry)
    assert entry.state is ConfigEntryState.LOADED
    assert node.calls == []

    ports = await _ports(hass)
    assert set(ports) == {
        f"mygekko-node://127.0.0.1:{node.tcp_port}?com=1",
        f"mygekko-node://127.0.0.1:{node.tcp_port}?com=2",
    }
    assert ports[node.url].description == "NODE 127.0.0.1 COM 1"
    assert ports[node.url].manufacturer == "myGEKKO"
    assert await usb.async_is_serial_port_present(hass, node.url)

    (device,) = dr.async_entries_for_config_entry(device_registry, entry.entry_id)
    assert device.sw_version == NODE_VERSION
    assert device.model == "NODE"

    assert await hass.config_entries.async_unload(entry.entry_id)
    assert await _ports(hass) == {}
    assert not await usb.async_is_serial_port_present(hass, node.url)


async def test_unreachable_node_is_retried(hass: HomeAssistant, node: FakeNode) -> None:
    """A node that does not answer has no ports; its address still opens."""
    entry, url = _entry(node), node.url
    await node.stop()
    await _setup(hass, entry)

    assert entry.state is ConfigEntryState.SETUP_RETRY
    assert await _ports(hass) == {}
    assert get_uri_handler(url).async_transport_cls is NodeSerialTransport


async def test_entry_without_a_node_is_refused(hass: HomeAssistant) -> None:
    """An entry of the first version names no node and cannot be migrated."""
    entry = MockConfigEntry(domain=DOMAIN, version=1, title="myGEKKO Node")
    await _setup(hass, entry)

    assert entry.state is ConfigEntryState.MIGRATION_ERROR
    assert get_uri_handler("mygekko-node://192.0.2.10").async_transport_cls is (
        NodeSerialTransport
    )


async def test_serial_sensor_of_home_assistant_reads_from_a_node(
    hass: HomeAssistant, node: FakeNode
) -> None:
    """The built-in serial sensor takes the address like a device path."""
    await _setup(hass, _entry(node))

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


@pytest.fixture(autouse=True)
def _custom_integrations(enable_custom_integrations: None) -> None:
    """Let Home Assistant load the integration under test."""
