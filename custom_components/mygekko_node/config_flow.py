"""Config flow for the myGEKKO Node integration."""

from __future__ import annotations

from typing import Any

from homeassistant.config_entries import ConfigFlow, ConfigFlowResult
from homeassistant.const import CONF_HOST, CONF_PORT
from homeassistant.helpers.selector import (
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    TextSelector,
)
import probatio

from .const import CONF_COM_PORTS, DOMAIN, LOGGER, MODEL
from .node import DEFAULT_TCP_PORT, inspect_node

_SCHEMA = probatio.Schema(
    {
        probatio.Required(CONF_HOST): TextSelector(),
        probatio.Required(CONF_PORT): NumberSelector(
            NumberSelectorConfig(min=1, max=65535, mode=NumberSelectorMode.BOX)
        ),
    }
)


async def _async_inspect(
    user_input: dict[str, Any],
) -> tuple[dict[str, Any], str | None]:
    """Ask the node for its COM ports; return entry data and an error key."""
    data: dict[str, Any] = {
        CONF_HOST: user_input[CONF_HOST].strip(),
        CONF_PORT: int(user_input[CONF_PORT]),
    }
    try:
        info = await inspect_node(data[CONF_HOST], data[CONF_PORT])
    except OSError as err:
        LOGGER.debug("Cannot reach a node at %s: %r", data[CONF_HOST], err)
        return data, "cannot_connect"
    except Exception:  # noqa: BLE001
        LOGGER.exception("Unexpected error while asking %s", data[CONF_HOST])
        return data, "unknown"
    if not info.com_ports:
        return data, "no_com_ports"
    data[CONF_COM_PORTS] = list(info.com_ports)
    return data, None


class MyGekkoNodeConfigFlow(ConfigFlow, domain=DOMAIN):
    """Ask for the address of a node and find its COM ports."""

    VERSION = 2

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Add a node."""
        errors: dict[str, str] = {}

        if user_input is not None:
            data, error = await _async_inspect(user_input)
            self._async_abort_entries_match(
                {CONF_HOST: data[CONF_HOST], CONF_PORT: data[CONF_PORT]}
            )
            if error is None:
                return self.async_create_entry(
                    title=f"{MODEL} {data[CONF_HOST]}", data=data
                )
            errors["base"] = error

        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(
                _SCHEMA, user_input or {CONF_PORT: DEFAULT_TCP_PORT}
            ),
            errors=errors,
        )

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Change the address of a node and look for its COM ports again."""
        entry = self._get_reconfigure_entry()
        errors: dict[str, str] = {}

        if user_input is not None:
            data, error = await _async_inspect(user_input)
            if any(
                other.entry_id != entry.entry_id
                and other.data[CONF_HOST] == data[CONF_HOST]
                and other.data[CONF_PORT] == data[CONF_PORT]
                for other in self._async_current_entries()
            ):
                return self.async_abort(reason="already_configured")
            if error is None:
                return self.async_update_reload_and_abort(entry, data=data)
            errors["base"] = error

        return self.async_show_form(
            step_id="reconfigure",
            data_schema=self.add_suggested_values_to_schema(
                _SCHEMA,
                user_input
                or {CONF_HOST: entry.data[CONF_HOST], CONF_PORT: entry.data[CONF_PORT]},
            ),
            errors=errors,
        )
