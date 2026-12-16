"""Poll upsd."""

from __future__ import annotations

import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import (
    CoordinatorEntity,
    DataUpdateCoordinator,
    UpdateFailed,
)

from .const import DOMAIN, SCAN_INTERVAL
from .nut_client import NutClient, NutError

_LOGGER = logging.getLogger(__name__)


class UpsCoordinator(DataUpdateCoordinator[dict[str, str]]):
    """Variables of one UPS, plus what it supports."""

    def __init__(
        self, hass: HomeAssistant, entry: ConfigEntry, client: NutClient, ups: str
    ) -> None:
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=f"{DOMAIN}_{ups}",
            update_interval=SCAN_INTERVAL,
        )
        self.client = client
        self.ups = ups
        self.commands: list[str] = []
        self.writable: list[str] = []

    async def async_load_features(self) -> None:
        self.commands = await self.client.list_commands(self.ups)
        self.writable = sorted(await self.client.list_writable(self.ups))

    async def _async_update_data(self) -> dict[str, str]:
        try:
            return await self.client.list_vars(self.ups)
        except NutError as err:
            raise UpdateFailed(str(err)) from err


class UpsEntity(CoordinatorEntity[UpsCoordinator]):
    """Entity attached to the UPS device."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: UpsCoordinator, key: str) -> None:
        super().__init__(coordinator)
        entry_id = coordinator.config_entry.entry_id
        data = coordinator.data
        self._attr_unique_id = f"{entry_id}_{key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry_id)},
            name=coordinator.ups,
            manufacturer=data.get("device.mfr"),
            model=data.get("device.model"),
            serial_number=data.get("device.serial") or data.get("ups.serial"),
            sw_version=data.get("ups.firmware"),
        )
