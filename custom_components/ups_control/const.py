"""Constants."""

from datetime import timedelta

from homeassistant.const import Platform

DOMAIN = "ups_control"

ADDON_SLUG = "a0d7b954_nut"
ADDON_NAME = "Network UPS Tools"

CONF_UPS = "ups"
CONF_USE_ADDON = "use_addon"
# Entity IDs and names remembered from the NUT integration, per NUT variable.
CONF_ADOPTED = "adopted"
NUT_DOMAIN = "nut"

DEFAULT_PORT = 3493
SCAN_INTERVAL = timedelta(seconds=30)

PLATFORMS = [Platform.BUTTON, Platform.NUMBER, Platform.SENSOR]
