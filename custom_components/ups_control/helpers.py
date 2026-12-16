"""Pure logic: what to do with the add-on, and how to present UPS features.

No Home Assistant imports, so it can be tested on its own.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .sensor_types import SENSORS, STATE_TYPES

CONTROL_USER = "ups_control"

# Plans for the NUT add-on. Everything except CONNECT changes something on the
# host and must be confirmed by the user first.
PLAN_INSTALL = "install"
PLAN_CONFIGURE = "configure"
PLAN_START = "start"
PLAN_CONNECT = "connect"


def find_user(options: dict[str, Any]) -> tuple[str, str] | None:
    """Return credentials from the add-on options that may control the UPS.

    A user with every command and `set` wins; otherwise any user with at
    least one command is reused, so the add-on never needs a restart just to
    widen somebody's rights.
    """
    candidates: list[tuple[int, str, str]] = []
    for user in options.get("users") or []:
        username = user.get("username")
        password = user.get("password")
        commands = [str(item).lower() for item in user.get("instcmds") or []]
        if not username or not password or not commands:
            continue
        actions = [str(item).lower() for item in user.get("actions") or []]
        score = 2 * ("all" in commands) + ("set" in actions)
        candidates.append((score, username, password))
    if not candidates:
        return None
    _, username, password = max(candidates, key=lambda item: item[0])
    return username, password


def with_control_user(options: dict[str, Any], password: str) -> dict[str, Any]:
    """Return the add-on options with our user added and the rest preserved."""
    users = [
        user
        for user in options.get("users") or []
        if user.get("username") and user.get("username") != CONTROL_USER
    ]
    users.append(
        {
            "username": CONTROL_USER,
            "password": password,
            "instcmds": ["all"],
            "actions": ["set"],
        }
    )
    shutdown_host = options.get("shutdown_host", False)
    return {
        **options,
        "users": users,
        "devices": options.get("devices")
        or [{"name": "ups", "driver": "usbhid-ups", "port": "auto", "config": []}],
        "mode": options.get("mode") or "netserver",
        "shutdown_host": shutdown_host is True or str(shutdown_host).lower() == "true",
    }


def plan_addon(installed: bool, running: bool, options: dict[str, Any]) -> str:
    """Decide what has to happen to the add-on before we can connect."""
    if not installed:
        return PLAN_INSTALL
    if find_user(options) is None:
        return PLAN_CONFIGURE
    return PLAN_CONNECT if running else PLAN_START


def slug(value: str) -> str:
    """Turn a NUT name into the tail of an entity ID."""
    return "".join(c if c.isalnum() else "_" for c in value.lower()).strip("_")


# Commands that cannot cut power or wear the battery. Every other command,
# including ones we do not know, is created disabled.
SAFE_COMMANDS = frozenset(
    {
        "beeper.disable",
        "beeper.enable",
        "beeper.mute",
        "beeper.toggle",
        "load.on",
        "shutdown.stop",
        "test.battery.start.quick",
        "test.battery.stop",
    }
)


# Commands with a translated name in translations/*.json.
NAMED_COMMANDS = SAFE_COMMANDS | {
    "beeper.off",
    "beeper.on",
    "driver.killpower",
    "driver.reload",
    "driver.reload-or-error",
    "driver.reload-or-exit",
    "load.off",
    "load.off.delay",
    "load.on.delay",
    "shutdown.default",
    "shutdown.return",
    "shutdown.stayoff",
    "test.battery.start.deep",
}


def readable(name: str) -> str:
    """Name for something we have no translation for."""
    return name.replace(".", " ").replace("_", " ").replace("-", " ").capitalize()


@dataclass(frozen=True)
class Setting:
    """Range and unit of a writable numeric variable."""

    minimum: float = 0
    maximum: float = 100000
    unit: str | None = None
    enabled: bool = False


# NUT does not report ranges for these, so they are generous; the UPS itself
# rejects or rounds values it cannot take.
SETTINGS: dict[str, Setting] = {
    "battery.charge.low": Setting(0, 100, "%", True),
    "battery.runtime.low": Setting(0, 7200, "s", True),
    "ups.delay.shutdown": Setting(0, 7200, "s", True),
    "ups.delay.start": Setting(0, 7200, "s", True),
    "input.transfer.low": Setting(90, 230, "V"),
    "input.transfer.high": Setting(220, 320, "V"),
}

# Variables with a translated name in translations/*.json.
NAMED_SETTINGS = frozenset(SETTINGS) | {"driver.debug", "driver.flag.allow_killpower"}


def as_number(value: str | None) -> float | None:
    """Parse a NUT value, or None when it is not a plain number."""
    if value is None:
        return None
    try:
        number = float(value)
    except ValueError:
        return None
    if number != number or number in (float("inf"), float("-inf")):
        return None
    return number


def format_number(value: float) -> str:
    """Write a number the way upsrw would."""
    return str(int(value)) if value == int(value) else str(value)


# Sensors, and taking them over from Home Assistant's NUT integration.

KEY_STATUS = "ups.status"
KEY_STATUS_DISPLAY = "ups.status.display"
KEY_ALARM = "ups.alarm"
AMBIENT_SENSORS = {
    "ambient.humidity",
    "ambient.humidity.status",
    "ambient.temperature",
    "ambient.temperature.status",
}


def sensor_keys(variables: dict[str, str]) -> list[str]:
    """The sensors the NUT integration would create for these variables."""
    ambient = variables.get("ambient.present") != "no"
    return [
        key
        for key in SENSORS
        if (
            key in variables
            or key == KEY_ALARM
            or (key == KEY_STATUS_DISPLAY and KEY_STATUS in variables)
        )
        and (ambient or key not in AMBIENT_SENSORS)
    ]


def sensor_value(key: str, variables: dict[str, str]) -> str | None:
    """State of one sensor."""
    if key != KEY_STATUS_DISPLAY:
        value = variables.get(key)
        options = SENSORS[key][5]
        return value if options is None or value in options else None
    try:
        return ", ".join(STATE_TYPES[flag] for flag in variables[KEY_STATUS].split())
    except KeyError:
        return None


def adopted_key(unique_id: str) -> str | None:
    """NUT variable behind a unique ID of the NUT integration (`<device>_<variable>`)."""
    matches = [key for key in SENSORS if unique_id.endswith(f"_{key}")]
    return max(matches, key=len) if matches else None


def was_enabled(disabled_by: str | None) -> bool:
    """Whether an entity was in use before its integration was disabled.

    Disabling a whole integration or device marks every enabled entity, which
    says nothing about the choice made for that entity.
    """
    return disabled_by in (None, "config_entry", "device")


def same_ups(
    other: dict[str, Any], ups: str, host: str, port: int, use_addon: bool
) -> bool:
    """Whether a NUT integration entry reads the same UPS as this one.

    With the add-on the other entry may reach it by IP or `localhost`, so only
    the port and the UPS name are compared.
    """
    if other.get("alias") not in (None, ups) or other.get("port") != port:
        return False
    return use_addon or str(other.get("host", "")).lower() == host.lower()
