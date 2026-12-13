"""Manage the NUT add-on through the Supervisor."""

from __future__ import annotations

import asyncio
import logging
import secrets

from homeassistant.components.hassio import AddonError, AddonManager, AddonState
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.singleton import singleton

from .const import ADDON_NAME, ADDON_SLUG, DEFAULT_PORT, DOMAIN
from .helpers import (
    CONTROL_USER,
    PLAN_CONFIGURE,
    PLAN_CONNECT,
    PLAN_INSTALL,
    find_user,
    plan_addon,
    with_control_user,
)
from .nut_client import NutClient, NutError

_LOGGER = logging.getLogger(__name__)

START_ATTEMPTS = 30
START_DELAY = 2


@singleton(f"{DOMAIN}_addon_manager")
@callback
def get_addon_manager(hass: HomeAssistant) -> AddonManager:
    """Return the only manager instance for the NUT add-on."""
    return AddonManager(hass, _LOGGER, ADDON_NAME, ADDON_SLUG)


async def async_get_plan(hass: HomeAssistant) -> str:
    """Look at the add-on without changing it."""
    info = await get_addon_manager(hass).async_get_addon_info()
    return plan_addon(
        info.state is not AddonState.NOT_INSTALLED,
        info.state is AddonState.RUNNING,
        info.options,
    )


async def async_get_connection(hass: HomeAssistant) -> dict:
    """Return host, port and credentials from a running add-on.

    Never installs, starts or restarts anything.
    """
    info = await get_addon_manager(hass).async_get_addon_info()
    if info.state is not AddonState.RUNNING or not info.hostname:
        raise AddonError(f"The {ADDON_NAME} add-on is not running")
    if (user := find_user(info.options)) is None:
        raise AddonError(f"The {ADDON_NAME} add-on has no user that can run commands")
    return {
        "host": info.hostname,
        "port": DEFAULT_PORT,
        "username": user[0],
        "password": user[1],
    }


async def async_apply_plan(hass: HomeAssistant, plan: str) -> dict:
    """Carry out a plan the user has confirmed, then wait for upsd."""
    manager = get_addon_manager(hass)

    if plan != PLAN_CONNECT:
        if plan == PLAN_INSTALL:
            await manager.async_install_addon()
        info = await manager.async_get_addon_info()

        if plan in (PLAN_INSTALL, PLAN_CONFIGURE) and find_user(info.options) is None:
            password = secrets.token_urlsafe(24)
            try:
                await manager.async_set_addon_options(
                    with_control_user(info.options, password)
                )
            except AddonError as err:
                # Supervisor echoes rejected options back in the message.
                raise AddonError(str(err).replace(password, "***")) from None
            _LOGGER.info("Added user %s to the %s add-on", CONTROL_USER, ADDON_NAME)

        if info.state is AddonState.RUNNING:
            if plan == PLAN_CONFIGURE:
                await manager.async_restart_addon()
        else:
            await manager.async_start_addon()

    return await _async_wait_for_upsd(hass)


async def _async_wait_for_upsd(hass: HomeAssistant) -> dict:
    last_error: Exception | None = None
    for _ in range(START_ATTEMPTS):
        try:
            connection = await async_get_connection(hass)
            client = NutClient(connection["host"], connection["port"])
            if await client.list_ups():
                return connection
        except (AddonError, NutError) as err:
            last_error = err
        await asyncio.sleep(START_DELAY)
    raise AddonError(f"The {ADDON_NAME} add-on reports no UPS: {last_error or 'empty list'}")
