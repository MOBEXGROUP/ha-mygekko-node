"""Serial ports of myGEKKO NODE devices for Home Assistant.

The integration has no entities. While it is set up, Home Assistant opens
``mygekko-node://host[:port][?com=N]`` like any other serial port.
"""

from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant

from .transport import register, unregister


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Make the URI scheme available."""
    register()
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Remove the URI scheme."""
    unregister()
    return True
