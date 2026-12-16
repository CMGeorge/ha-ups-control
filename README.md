# UPS Control (NUT) for Home Assistant

Sensors, every instant command and every writable setting of your UPS as Home Assistant entities.

The official [NUT integration](https://www.home-assistant.io/integrations/nut) gives you sensors and
offers some commands as device actions. This integration can replace it: the same **sensors**, a
**button** for every command the UPS reports, and a **number** for every numeric variable `upsrw` can
change.

> [!CAUTION]
> Several commands **cut power to everything plugged into the UPS**, possibly including the machine
> that runs Home Assistant. Home Assistant cannot turn the load back on once it has lost power.
> Enable only what you need.

> [!WARNING]
> Early version, used on one installation (NUT add-on, NJoy 3000): setup, buttons, numbers and taking
> over the sensors work there. Running the individual commands, changing settings and the
> own-server option have **not been verified**.

## Requirements

- Home Assistant 2025.6 or newer (checked against its source, not run on that version)
- A NUT server: either the **Network UPS Tools** add-on (Home Assistant OS / Supervised) or your own

## Install

With HACS: add this repository as a custom repository (category *Integration*), download it and
restart Home Assistant.

By hand: copy `custom_components/ups_control` into your `config/custom_components/` and restart.

Then go to **Settings → Devices & services → Add integration → UPS Control (NUT)**.

### With the add-on

The integration looks at the add-on first and asks before changing anything:

| State of the add-on | What happens |
|---|---|
| Running, with a user that has `instcmds` | Connects. Nothing is changed. |
| Stopped, with such a user | Asks, then starts it. |
| No user can run commands | Asks, adds the user `ups_control` with a generated password, restarts it. Other options are kept. |
| Not installed | Asks, installs it, adds that user, starts it. |

An existing user with `instcmds: all` and `actions: set` is preferred. With a more limited user, some
buttons or settings are refused by the NUT server.

> [!NOTE]
> Installing, starting or restarting the add-on makes it probe the USB bus of the host. If other USB
> devices are in use (an external disk, for example), do it at a safe moment.

### With your own NUT server

Choose the manual option and enter host, port, user and password. The user needs `instcmds` and, for
settings, `actions = set` in `upsd.users`. The password is only checked when a command runs. To change
it, remove the integration and add it again.

## Replacing the official NUT integration

While the official integration still reads the same UPS, this one creates no sensors, so nothing is
doubled. It remembers the entity IDs, names and enabled state used there.

1. Install or update this integration and restart Home Assistant, **with the official one still set up**.
2. **Delete** the official **Network UPS Tools** integration (the add-on stays). Disabling it is not
   enough: its entities would still own the entity IDs.
3. Within about 30 seconds the sensors appear here with the same entity IDs, so dashboards,
   automations and history carry on.

Not carried over: per-entity customisations such as icon, unit or area, and automations built on the
official integration's *device actions* (use the buttons instead). Sensors for individual switchable
outlets and outlet switches are not provided.

If the official integration was never set up, the sensors appear right away.

## Entities

Entity IDs follow the NUT name of the UPS, for example `sensor.myups_battery_charge`,
`button.myups_beeper_mute` and `number.myups_battery_charge_low`. What appears depends on what your UPS and driver report.

**Enabled by default:** the beeper commands (except obsolete ones), quick battery test and stop,
`load.on`, `shutdown.stop`, the low battery thresholds and the shutdown/start delays.

**Disabled by default:** everything that can cut power, the deep battery test, `driver.*`, transfer
voltages, and any command this integration does not know. Enable them one by one on the device page.

Setting ranges are deliberately wide, because NUT does not report them. The UPS may reject or round a
value, and some models forget changed values after a restart.

## Tested hardware

| UPS | Driver | Commands / writable variables reported |
|---|---|---|
| NJoy 3000 (USB `0764:0601`) | `usbhid-ups` | 20 / 8 |

The table lists what that UPS reports; it does not mean each command has been run.

## Development

```bash
python3 tests/test_ups_control.py
```

The tests need only Python 3.12+, not Home Assistant.

## License

MIT. The sensor definitions, sensor names and icons are adapted from Home Assistant's
[NUT integration](https://github.com/home-assistant/core/tree/dev/homeassistant/components/nut),
licensed under the [Apache License 2.0](https://www.apache.org/licenses/LICENSE-2.0).
