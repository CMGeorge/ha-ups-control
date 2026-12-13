"""Config flow."""

from __future__ import annotations

import asyncio
from typing import Any

import voluptuous as vol

from homeassistant.components.hassio import AddonError
from homeassistant.config_entries import ConfigFlow, ConfigFlowResult
from homeassistant.const import CONF_HOST, CONF_PASSWORD, CONF_PORT, CONF_USERNAME
from homeassistant.helpers.hassio import is_hassio
from homeassistant.helpers.selector import (
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)

from .addon import async_apply_plan, async_get_plan
from .const import CONF_UPS, CONF_USE_ADDON, DEFAULT_PORT, DOMAIN
from .helpers import PLAN_CONNECT
from .nut_client import NutClient, NutError


class UpsControlConfigFlow(ConfigFlow, domain=DOMAIN):
    """Set up UPS Control."""

    VERSION = 1

    def __init__(self) -> None:
        self._data: dict[str, Any] = {}
        self._plan = PLAN_CONNECT
        self._task: asyncio.Task[dict] | None = None
        self._error = ""
        self._upses: list[str] = []

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        if not is_hassio(self.hass):
            return await self.async_step_manual()
        return self.async_show_menu(step_id="user", menu_options=["addon", "manual"])

    async def async_step_addon(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Inspect the add-on; ask before changing anything."""
        try:
            self._plan = await async_get_plan(self.hass)
        except AddonError as err:
            return self._abort_addon(str(err))
        if self._plan == PLAN_CONNECT:
            return await self.async_step_provision()
        return self.async_show_form(step_id=f"confirm_{self._plan}", data_schema=vol.Schema({}))

    async def async_step_confirm_install(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        return await self.async_step_provision()

    async def async_step_confirm_configure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        return await self.async_step_provision()

    async def async_step_confirm_start(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        return await self.async_step_provision()

    async def async_step_provision(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Run the confirmed plan while showing a progress spinner."""
        if self._task is None:
            self._task = self.hass.async_create_task(
                async_apply_plan(self.hass, self._plan)
            )
        if not self._task.done():
            return self.async_show_progress(
                step_id="provision",
                progress_action="provision",
                progress_task=self._task,
            )
        try:
            connection = self._task.result()
        except AddonError as err:
            self._error = str(err)
            return self.async_show_progress_done(next_step_id="failed")
        self._data = {**connection, CONF_USE_ADDON: True}
        return self.async_show_progress_done(next_step_id="select_ups")

    async def async_step_failed(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        return self._abort_addon(self._error)

    async def async_step_manual(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Connect to a NUT server run by someone else."""
        errors: dict[str, str] = {}
        if user_input is not None:
            client = NutClient(user_input[CONF_HOST], user_input[CONF_PORT])
            try:
                if await client.list_ups():
                    self._data = {**user_input, CONF_USE_ADDON: False}
                    return await self.async_step_select_ups()
                errors["base"] = "no_ups"
            except NutError:
                errors["base"] = "cannot_connect"
        schema = vol.Schema(
            {
                vol.Required(CONF_HOST): str,
                vol.Required(CONF_PORT, default=DEFAULT_PORT): vol.All(
                    vol.Coerce(int), vol.Range(min=1, max=65535)
                ),
                vol.Required(CONF_USERNAME): str,
                vol.Required(CONF_PASSWORD): TextSelector(
                    TextSelectorConfig(type=TextSelectorType.PASSWORD)
                ),
            }
        )
        return self.async_show_form(step_id="manual", data_schema=schema, errors=errors)

    async def async_step_select_ups(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        if user_input is not None:
            return await self._async_create(user_input[CONF_UPS])
        client = NutClient(self._data[CONF_HOST], self._data[CONF_PORT])
        try:
            self._upses = await client.list_ups()
        except NutError:
            return self.async_abort(reason="cannot_connect")
        if not self._upses:
            return self.async_abort(reason="no_ups")
        if len(self._upses) == 1:
            return await self._async_create(self._upses[0])
        return self.async_show_form(
            step_id="select_ups",
            data_schema=vol.Schema({vol.Required(CONF_UPS): vol.In(self._upses)}),
        )

    async def _async_create(self, ups: str) -> ConfigFlowResult:
        await self.async_set_unique_id(
            f"{self._data[CONF_HOST]}:{self._data[CONF_PORT]}:{ups}"
        )
        self._abort_if_unique_id_configured()
        return self.async_create_entry(
            title=f"UPS {ups}", data={**self._data, CONF_UPS: ups}
        )

    def _abort_addon(self, error: str) -> ConfigFlowResult:
        return self.async_abort(
            reason="addon_failed", description_placeholders={"error": error}
        )
