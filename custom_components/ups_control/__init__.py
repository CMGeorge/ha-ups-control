"""UPS Control: every NUT command and setting of a UPS as entities."""

from __future__ import annotations

from homeassistant.components.hassio import AddonError
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_HOST, CONF_PASSWORD, CONF_PORT, CONF_USERNAME
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryNotReady

from .addon import async_get_connection
from .const import CONF_UPS, CONF_USE_ADDON, PLATFORMS
from .coordinator import UpsCoordinator
from .nut_client import NutClient, NutError

type UpsConfigEntry = ConfigEntry[UpsCoordinator]


async def async_setup_entry(hass: HomeAssistant, entry: UpsConfigEntry) -> bool:
    """Connect to upsd. The add-on is only read here, never changed."""
    data = dict(entry.data)
    if data[CONF_USE_ADDON]:
        # Re-read, so a password changed in the add-on is picked up.
        try:
            data.update(await async_get_connection(hass))
        except AddonError as err:
            raise ConfigEntryNotReady(str(err)) from err

    client = NutClient(
        data[CONF_HOST], data[CONF_PORT], data[CONF_USERNAME], data[CONF_PASSWORD]
    )
    coordinator = UpsCoordinator(hass, entry, client, data[CONF_UPS])
    try:
        await coordinator.async_load_features()
    except NutError as err:
        raise ConfigEntryNotReady(str(err)) from err
    await coordinator.async_config_entry_first_refresh()

    entry.runtime_data = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: UpsConfigEntry) -> bool:
    """Unload. The add-on keeps running."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
