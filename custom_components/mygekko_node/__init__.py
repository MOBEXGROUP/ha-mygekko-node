"""Serial ports of myGEKKO NODE devices for Home Assistant.

The integration has no entities. While it is loaded, Home Assistant opens
``mygekko-node://host[:port][?com=N]`` like any other serial port. Each config
entry is one node; its COM ports show up wherever Home Assistant lists serial
ports.
"""

from __future__ import annotations

from dataclasses import dataclass
import logging

from homeassistant.components import usb
from homeassistant.components.usb import SerialDevice
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_HOST, CONF_PORT, EVENT_HOMEASSISTANT_STOP
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryNotReady
from homeassistant.helpers import config_validation as cv, device_registry as dr
from homeassistant.helpers.typing import ConfigType

from .const import CONF_COM_PORTS, DOMAIN, MANUFACTURER, MODEL
from .node import read_version
from .transport import build_url, register, unregister

_LOGGER = logging.getLogger(__name__)

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)


@dataclass(frozen=True, slots=True)
class NodeData:
    """What is known about a node while its entry is loaded."""

    version: str


type MyGekkoNodeConfigEntry = ConfigEntry[NodeData]


@callback
def _async_scan_serial_ports(hass: HomeAssistant) -> list[SerialDevice]:
    """Return the COM ports of the nodes that are set up."""
    return [
        SerialDevice(
            device=build_url(entry.data[CONF_HOST], entry.data[CONF_PORT], com_port),
            serial_number=None,
            manufacturer=MANUFACTURER,
            description=f"{entry.title} COM {com_port}",
        )
        for entry in hass.config_entries.async_loaded_entries(DOMAIN)
        for com_port in entry.data[CONF_COM_PORTS]
    ]


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Make the URI scheme available and announce the ports of the nodes."""
    register()

    @callback
    def _async_stop(event: Event) -> None:
        unregister()

    hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STOP, _async_stop)
    usb.async_register_serial_port_scanner(hass, _async_scan_serial_ports)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: MyGekkoNodeConfigEntry) -> bool:
    """Set up a node once it answers."""
    host: str = entry.data[CONF_HOST]
    try:
        version = await read_version(host, entry.data[CONF_PORT])
    except OSError as err:
        raise ConfigEntryNotReady(f"Cannot reach the node at {host}: {err}") from err
    entry.runtime_data = NodeData(version=version)

    dr.async_get(hass).async_get_or_create(
        config_entry_id=entry.entry_id,
        identifiers={(DOMAIN, entry.entry_id)},
        manufacturer=MANUFACTURER,
        model=MODEL,
        name=entry.title,
        sw_version=version,
    )

    # The scan runs a few seconds later, when the entry counts as loaded.
    usb.async_notify_serial_ports_changed(hass)
    return True


async def async_unload_entry(
    hass: HomeAssistant, entry: MyGekkoNodeConfigEntry
) -> bool:
    """Unload a node; its ports leave the list of serial ports."""
    usb.async_notify_serial_ports_changed(hass)
    return True


async def async_migrate_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Refuse entries from before nodes had their own entries."""
    if entry.version < 2:
        # Such an entry only loaded the URI scheme and names no node.
        _LOGGER.error(
            "The entry %r was created by a version without node entries; "
            "remove it and add the node with its address",
            entry.title,
        )
        return False
    return True
