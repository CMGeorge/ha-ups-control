"""Sensors for the UPS, replacing those of Home Assistant's NUT integration.

While the NUT integration still reads this UPS no sensors are created here, so
nothing is doubled. Its entity IDs and names are remembered instead, and used
once it has been removed, which keeps dashboards, automations and history.
"""

from __future__ import annotations

import logging

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorStateClass,
)
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import UpsConfigEntry
from .const import CONF_ADOPTED, CONF_USE_ADDON, NUT_DOMAIN
from .coordinator import UpsCoordinator, UpsEntity
from .helpers import adopted_key, same_ups, sensor_keys, sensor_value, slug, was_enabled
from .sensor_types import SENSORS

_LOGGER = logging.getLogger(__name__)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: UpsConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    coordinator = entry.runtime_data
    registry = er.async_get(hass)
    added = False

    @callback
    def _remember(others: list) -> None:
        """Store how the NUT integration names each variable."""
        found = {}
        for other in others:
            for item in er.async_entries_for_config_entry(registry, other.entry_id):
                key = adopted_key(item.unique_id)
                if item.domain != "sensor" or key is None:
                    continue
                found[key] = {
                    "entity_id": item.entity_id,
                    "name": item.name or item.original_name,
                    "enabled": was_enabled(item.disabled_by),
                }
        known = entry.data.get(CONF_ADOPTED, {})
        merged = {**known, **found}
        if merged != known:
            hass.config_entries.async_update_entry(
                entry, data={**entry.data, CONF_ADOPTED: merged}
            )

    @callback
    def _sync() -> None:
        """Add the sensors once the NUT integration no longer reads this UPS."""
        nonlocal added
        if added or not coordinator.data:
            return
        others = [
            other
            for other in hass.config_entries.async_entries(NUT_DOMAIN)
            if same_ups(
                other.data,
                coordinator.ups,
                coordinator.client.host,
                coordinator.client.port,
                entry.data[CONF_USE_ADDON],
            )
        ]
        if others:
            _remember(others)
            return
        adopted = entry.data.get(CONF_ADOPTED, {})
        for item in adopted.values():
            current = registry.async_get(item["entity_id"])
            if current and current.platform == NUT_DOMAIN:
                return  # still being removed: try again on the next refresh
        added = True
        async_add_entities(
            UpsSensor(coordinator, key, adopted.get(key))
            for key in sensor_keys(coordinator.data)
        )

    entry.async_on_unload(coordinator.async_add_listener(_sync))
    _sync()
    if not added:
        _LOGGER.info(
            "Sensors for %s are left to the NUT integration until it is removed "
            "(disabling it is not enough, its entities keep their IDs)",
            coordinator.ups,
        )


class UpsSensor(UpsEntity, SensorEntity):
    """One NUT variable."""

    def __init__(
        self, coordinator: UpsCoordinator, key: str, adopted: dict | None
    ) -> None:
        super().__init__(coordinator, key)
        unit, device_class, state_class, diagnostic, enabled, options = SENSORS[key]
        self._key = key
        self._attr_native_unit_of_measurement = unit
        if device_class:
            self._attr_device_class = SensorDeviceClass(device_class)
        if state_class:
            self._attr_state_class = SensorStateClass(state_class)
        if options:
            self._attr_options = list(options)
        if diagnostic:
            self._attr_entity_category = EntityCategory.DIAGNOSTIC
        if adopted and adopted.get("name"):
            self._attr_name = adopted["name"]
        else:
            self._attr_translation_key = slug(key)
        self._attr_entity_registry_enabled_default = (
            adopted["enabled"] if adopted else enabled
        )
        self.entity_id = (
            adopted["entity_id"]
            if adopted
            else f"sensor.{slug(coordinator.ups)}_{slug(key)}"
        )

    @property
    def native_value(self) -> str | None:
        return sensor_value(self._key, self.coordinator.data)
