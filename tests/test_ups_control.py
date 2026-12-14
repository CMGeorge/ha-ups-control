"""Tests for custom_components/ups_control that need no Home Assistant.

Run: python3 tests/test_ups_control.py
"""

import asyncio
import importlib
import json
import re
import sys
import types
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent / "custom_components" / "ups_control"


# Stand-in package, so relative imports between the pure modules work.
PACKAGE = types.ModuleType("ups_pkg")
PACKAGE.__path__ = [str(ROOT)]
sys.modules["ups_pkg"] = PACKAGE


def load(name):
    """Import one module without running the package (which needs HA)."""
    return importlib.import_module(f"ups_pkg.{name}")


nut = load("nut_client")
helpers = load("helpers")

# The commands and writable variables of the real UPS (upscmd -l / upsrw).
COMMANDS = """beeper.disable beeper.enable beeper.mute beeper.off beeper.on
driver.killpower driver.reload driver.reload-or-error driver.reload-or-exit
load.off load.off.delay load.on load.on.delay shutdown.default shutdown.return
shutdown.stayoff shutdown.stop test.battery.start.deep test.battery.start.quick
test.battery.stop""".split()
WRITABLE = {
    "battery.charge.low": "10",
    "battery.runtime.low": "300",
    "driver.debug": "0",
    "driver.flag.allow_killpower": "0",
    "input.transfer.high": "300",
    "input.transfer.low": "190",
    "ups.delay.shutdown": "60",
    "ups.delay.start": "120",
}


class FakeUpsd:
    """Just enough of upsd, with authentication enforced like the real one."""

    def __init__(self):
        self.vars = {**WRITABLE, "device.model": 'UPS "3000"'}
        self.ran = []
        self.lines = []

    async def __aenter__(self):
        self.server = await asyncio.start_server(self.handle, "127.0.0.1", 0)
        self.port = self.server.sockets[0].getsockname()[1]
        return self

    async def __aexit__(self, *_):
        self.server.close()

    async def handle(self, reader, writer):
        user = password = None
        while raw := await reader.readline():
            line = raw.decode().rstrip("\n")
            self.lines.append(line)
            word, _, rest = line.partition(" ")
            authorised = user == "u" and password == 'p "q"\\'
            if word == "USERNAME":
                user, out = nut.unquote(rest), ["OK"]
            elif word == "PASSWORD":
                password, out = nut.unquote(rest), ["OK"]
            elif word == "LIST":
                out = self.listing(rest)
            elif word == "INSTCMD":
                ups, command = rest.split(" ")
                if not authorised:
                    out = ["ERR ACCESS-DENIED"]
                else:
                    self.ran.append(command)
                    out = ["OK"]
            elif rest.startswith("VAR "):
                _, ups, name, value = rest.split(" ", 3)
                if authorised:
                    self.vars[name] = nut.unquote(value)
                out = ["OK"] if authorised else ["ERR ACCESS-DENIED"]
            else:
                out = ["ERR UNKNOWN-COMMAND"]
            writer.write("".join(f"{x}\n" for x in out).encode())
            await writer.drain()
        writer.close()

    def listing(self, what):
        def value(v):
            return nut.quote(v)

        if what == "UPS":
            rows = ['UPS njoy "NJoy"']
        elif what == "CMD njoy":
            rows = [f"CMD njoy {c}" for c in COMMANDS]
        elif what == "VAR njoy":
            rows = [f"VAR njoy {k} {value(v)}" for k, v in self.vars.items()]
        elif what == "RW njoy":
            rows = [f"RW njoy {k} {value(self.vars[k])}" for k in WRITABLE]
        else:
            return ["ERR UNKNOWN-UPS"]
        return [f"BEGIN LIST {what}", *rows, f"END LIST {what}"]


class ClientTest(unittest.IsolatedAsyncioTestCase):
    async def test_reading(self):
        async with FakeUpsd() as upsd:
            client = nut.NutClient("127.0.0.1", upsd.port)
            self.assertEqual(await client.list_ups(), ["njoy"])
            self.assertEqual(await client.list_commands("njoy"), sorted(COMMANDS))
            self.assertEqual(await client.list_writable("njoy"), WRITABLE)
            self.assertEqual(
                (await client.list_vars("njoy"))["device.model"], 'UPS "3000"'
            )
            with self.assertRaises(nut.NutCommandError):
                await client.list_vars("nope")

    async def test_command_and_setting_with_password(self):
        async with FakeUpsd() as upsd:
            client = nut.NutClient("127.0.0.1", upsd.port, "u", 'p "q"\\')
            await client.run_command("njoy", "beeper.mute")
            await client.set_var("njoy", "battery.charge.low", "20")
            self.assertEqual(upsd.ran, ["beeper.mute"])
            self.assertEqual(upsd.vars["battery.charge.low"], "20")

    async def test_refused_without_leaking_password(self):
        async with FakeUpsd() as upsd:
            client = nut.NutClient("127.0.0.1", upsd.port, "u", "wrong-secret")
            with self.assertRaises(nut.NutCommandError) as caught:
                await client.run_command("njoy", "load.off")
            self.assertEqual(str(caught.exception), "ACCESS-DENIED")
            self.assertEqual(upsd.ran, [])

    async def test_no_server(self):
        async with FakeUpsd() as upsd:
            port = upsd.port
        with self.assertRaises(nut.NutConnectionError):
            await nut.NutClient("127.0.0.1", port).list_ups()

    async def test_line_breaks_rejected(self):
        with self.assertRaises(nut.NutError):
            nut.quote("a\nINSTCMD njoy load.off")


class PlanTest(unittest.TestCase):
    user = {"username": "homeassistant", "password": "x", "instcmds": ["all"], "actions": ["set"]}

    def test_existing_user_is_reused_without_changes(self):
        options = {"users": [self.user]}
        self.assertEqual(helpers.plan_addon(True, True, options), helpers.PLAN_CONNECT)
        self.assertEqual(helpers.find_user(options), ("homeassistant", "x"))

    def test_limited_user_is_reused_but_full_one_wins(self):
        limited = {"username": "a", "password": "y", "instcmds": ["beeper.mute"], "actions": []}
        self.assertEqual(helpers.find_user({"users": [limited]}), ("a", "y"))
        self.assertEqual(helpers.find_user({"users": [limited, self.user]})[0], "homeassistant")

    def test_plans(self):
        self.assertEqual(helpers.plan_addon(False, False, {}), helpers.PLAN_INSTALL)
        self.assertEqual(helpers.plan_addon(True, True, {"users": []}), helpers.PLAN_CONFIGURE)
        self.assertEqual(
            helpers.plan_addon(True, False, {"users": [self.user]}), helpers.PLAN_START
        )

    def test_adding_our_user_preserves_the_rest(self):
        other = {"username": "other", "password": "z", "instcmds": [], "actions": []}
        devices = [{"name": "njoy", "driver": "usbhid-ups", "port": "auto", "config": []}]
        options = {"users": [other], "devices": devices, "mode": "netserver",
                   "shutdown_host": "false", "log_level": "info"}
        result = helpers.with_control_user(options, "secret")
        self.assertEqual(result["devices"], devices)
        self.assertEqual(result["log_level"], "info")
        self.assertIs(result["shutdown_host"], False)
        self.assertEqual([u["username"] for u in result["users"]], ["other", "ups_control"])
        self.assertEqual(helpers.find_user(result), ("ups_control", "secret"))

    def test_blank_default_user_of_a_fresh_install_is_dropped(self):
        fresh = {"users": [{"username": "", "password": "", "instcmds": ["all"]}]}
        self.assertEqual(len(helpers.with_control_user(fresh, "s")["users"]), 1)


class PresentationTest(unittest.TestCase):
    def test_every_entity_of_the_real_ups_is_translated(self):
        for language in ("en", "ro"):
            entity = json.loads((ROOT / "translations" / f"{language}.json").read_text())["entity"]
            self.assertEqual({helpers.slug(c) for c in COMMANDS} - set(entity["button"]), set())
            self.assertEqual({helpers.slug(v) for v in WRITABLE} - set(entity["number"]), set())

    def test_names_match_the_translation_files(self):
        entity = json.loads((ROOT / "translations" / "en.json").read_text())["entity"]
        self.assertEqual({helpers.slug(c) for c in helpers.NAMED_COMMANDS}, set(entity["button"]))
        self.assertEqual({helpers.slug(v) for v in helpers.NAMED_SETTINGS}, set(entity["number"]))

    def test_unknown_features_get_a_readable_name(self):
        self.assertEqual(helpers.readable("calibrate.start"), "Calibrate start")
        self.assertEqual(helpers.readable("outlet.1.load.off"), "Outlet 1 load off")

    def test_nothing_that_cuts_power_is_enabled_by_default(self):
        for command in helpers.SAFE_COMMANDS:
            self.assertIsNone(re.match(r"(load\.off|shutdown\.(?!stop)|driver\.)", command))

    def test_numbers(self):
        self.assertEqual(helpers.as_number("300"), 300)
        self.assertIsNone(helpers.as_number("enabled"))
        self.assertIsNone(helpers.as_number("nan"))
        self.assertEqual(helpers.format_number(20.0), "20")
        for name, value in WRITABLE.items():
            setting = helpers.SETTINGS.get(name, helpers.Setting())
            self.assertTrue(setting.minimum <= float(value) <= setting.maximum, name)

    def test_sensors_follow_the_variables(self):
        variables = {
            "battery.charge": "100",
            "ups.status": "OL CHRG",
            "ups.load": "0",
            "driver.name": "usbhid-ups",
        }
        keys = helpers.sensor_keys(variables)
        self.assertEqual(
            set(keys),
            {"battery.charge", "ups.status", "ups.status.display", "ups.load", "ups.alarm"},
        )
        self.assertEqual(
            helpers.sensor_value("ups.status.display", variables), "Online, Battery Charging"
        )
        self.assertEqual(helpers.sensor_value("ups.status", variables), "OL CHRG")
        self.assertIsNone(helpers.sensor_value("ups.alarm", variables))
        self.assertIsNone(helpers.sensor_value("ups.status.display", {"ups.status": "XX"}))
        self.assertIsNone(
            helpers.sensor_value("ups.beeper.status", {"ups.beeper.status": "odd"})
        )

    def test_takes_over_the_right_variable(self):
        for key in ("ups.status", "ups.status.display", "battery.voltage.nominal",
                    "input.voltage", "input.L1.current"):
            self.assertEqual(helpers.adopted_key(f"NJoy_UPS 3000_123_{key}"), key)
        self.assertIsNone(helpers.adopted_key("NJoy_UPS 3000_123_something.else"))

    def test_finds_the_nut_entry_of_the_same_ups(self):
        other = {"host": "a0d7b954-nut", "port": 3493, "alias": "njoy"}
        self.assertTrue(helpers.same_ups(other, "njoy", "a0d7b954-nut", 3493, False))
        self.assertTrue(helpers.same_ups({**other, "host": "localhost"}, "njoy", "a0d7b954-nut", 3493, True))
        self.assertFalse(helpers.same_ups({**other, "host": "nas"}, "njoy", "a0d7b954-nut", 3493, False))
        self.assertFalse(helpers.same_ups({**other, "alias": "rack"}, "njoy", "a0d7b954-nut", 3493, True))
        self.assertTrue(helpers.same_ups({**other, "alias": None}, "njoy", "a0d7b954-nut", 3493, False))

    def test_disabling_the_integration_does_not_disable_the_sensors(self):
        for reason in (None, "config_entry", "device"):
            self.assertTrue(helpers.was_enabled(reason), reason)
        for reason in ("integration", "user", "hass"):
            self.assertFalse(helpers.was_enabled(reason), reason)

    def test_every_sensor_has_a_name(self):
        for language in ("en", "ro"):
            text = (ROOT / "translations" / f"{language}.json").read_text()
            names = json.loads(text)["entity"]["sensor"]
            for key, spec in helpers.SENSORS.items():
                entry = names[helpers.slug(key)]
                self.assertTrue(entry["name"], key)
                if spec[5]:
                    self.assertEqual(set(entry["state"]), set(spec[5]), key)


if __name__ == "__main__":
    unittest.main()
