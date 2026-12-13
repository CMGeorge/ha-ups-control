"""One button per instant command the UPS supports."""

from __future__ import annotations

from homeassistant.components.button import ButtonEntity
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import UpsConfigEntry
from .coordinator import UpsCoordinator, UpsEntity
from .helpers import NAMED_COMMANDS, SAFE_COMMANDS, readable, slug
from .nut_client import NutError


async def async_setup_entry(
    hass: HomeAssistant,
    entry: UpsConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    coordinator = entry.runtime_data
    async_add_entities(
        UpsCommandButton(coordinator, command) for command in coordinator.commands
    )


class UpsCommandButton(UpsEntity, ButtonEntity):
    """Run one instant command."""

    def __init__(self, coordinator: UpsCoordinator, command: str) -> None:
        super().__init__(coordinator, command)
        self._command = command
        if command in NAMED_COMMANDS:
            self._attr_translation_key = slug(command)
        else:
            self._attr_name = readable(command)
        self._attr_entity_registry_enabled_default = command in SAFE_COMMANDS
        # Fixed ID, independent of the UI language, so dashboards can rely on it.
        self.entity_id = f"button.{slug(coordinator.ups)}_{slug(command)}"

    async def async_press(self) -> None:
        try:
            await self.coordinator.client.run_command(
                self.coordinator.ups, self._command
            )
        except NutError as err:
            raise HomeAssistantError(f"UPS refused {self._command}: {err}") from err
        await self.coordinator.async_request_refresh()
