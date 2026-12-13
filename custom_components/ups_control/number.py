"""Writable numeric UPS variables (what `upsrw` can change)."""

from __future__ import annotations

from homeassistant.components.number import NumberEntity, NumberMode
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import UpsConfigEntry
from .coordinator import UpsCoordinator, UpsEntity
from .helpers import (
    NAMED_SETTINGS,
    SETTINGS,
    Setting,
    as_number,
    format_number,
    readable,
    slug,
)
from .nut_client import NutError


async def async_setup_entry(
    hass: HomeAssistant,
    entry: UpsConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    coordinator = entry.runtime_data
    async_add_entities(
        UpsSettingNumber(coordinator, name)
        for name in coordinator.writable
        if as_number(coordinator.data.get(name)) is not None
    )


class UpsSettingNumber(UpsEntity, NumberEntity):
    """One writable variable."""

    _attr_entity_category = EntityCategory.CONFIG
    _attr_mode = NumberMode.BOX
    _attr_native_step = 1

    def __init__(self, coordinator: UpsCoordinator, name: str) -> None:
        super().__init__(coordinator, name)
        self._name = name
        setting = SETTINGS.get(name, Setting())
        self._attr_native_min_value = setting.minimum
        self._attr_native_max_value = setting.maximum
        self._attr_native_unit_of_measurement = setting.unit
        self._attr_entity_registry_enabled_default = setting.enabled
        if name in NAMED_SETTINGS:
            self._attr_translation_key = slug(name)
        else:
            self._attr_name = readable(name)
        self.entity_id = f"number.{slug(coordinator.ups)}_{slug(name)}"

    @property
    def native_value(self) -> float | None:
        return as_number(self.coordinator.data.get(self._name))

    async def async_set_native_value(self, value: float) -> None:
        try:
            await self.coordinator.client.set_var(
                self.coordinator.ups, self._name, format_number(value)
            )
        except NutError as err:
            raise HomeAssistantError(f"UPS refused {self._name}: {err}") from err
        await self.coordinator.async_request_refresh()
