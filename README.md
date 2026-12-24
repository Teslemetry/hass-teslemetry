**Teslemetry requires Home Assistant 2026.11 or newer.**

# Teslemetry

[![GitHub Release][releases-shield]][releases]
[![GitHub Activity][commits-shield]][commits]
[![License][license-shield]](LICENSE)

![Project Maintenance][maintenance-shield]

[![Discord][discord-shield]][discord]

**This integration requires an account and subscription from Teslemetry.com**

## Installation

Requires Home Assistant 2026.11 or later, which has the Home Assistant Marketplace built in.

[![Open your Home Assistant instance and open a repository inside the Home Assistant Marketplace.](https://my.home-assistant.io/badges/marketplace_repository.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=Teslemetry&repository=hass-teslemetry&category=Integration)

1. Add https://github.com/Teslemetry/hass-teslemetry as a repository in the Marketplace (or click the link above).
2. Search for Teslemetry and install.
3. Restart Home Assistant.

**Checkout the full documentation at https://teslemetry.com/docs/home-assistant/features**

## Negative load power

On an energy site with a paired Powerwall, **Load power** is the value the Powerwall
gateway reports on your own network. If the site also has solar the Powerwalls do not
measure, such as a separate AC-coupled inverter, the gateway leaves that solar out. Load
power is then lower than what your home really uses, and it goes negative when the
unmeasured solar produces more than your home uses. Solar, battery and grid power still
add up to load power.

If something you send the value to needs it at 0 or above, such as PVOutput, use a
template sensor in `configuration.yaml`. Replace `sensor.my_home_load_power` with your
own load power sensor:

```yaml
template:
  - sensor:
      - name: "Load power at or above 0"
        unique_id: load_power_at_or_above_0
        device_class: power
        state_class: measurement
        unit_of_measurement: "kW"
        availability: "{{ has_value('sensor.my_home_load_power') }}"
        state: "{{ [states('sensor.my_home_load_power') | float, 0] | max }}"
```

The template expects the sensor in kW, its default unit. If you changed the unit, change
`unit_of_measurement` to match.

## Diagnostic log shipping (opt-in)

This build can ship this integration's logs to Teslemetry's ClickStack so
command/connection issues can be diagnosed without you pasting log files.

- **Off by default.** Only the integration's **Share logs with Teslemetry** option
  (Settings -> Devices & services -> Teslemetry -> Configure) turns shipping on and off.
  Once on, it stays on after a Home Assistant restart.
- **Debug logging does not start or stop shipping.** Home Assistant's debug logging for
  the integration only changes how much is shipped.
- **Only three loggers are shipped**: `custom_components.teslemetry`,
  `tesla_fleet_api`, and `teslemetry_stream`. No other integration or HA system log is
  ever read.
- Shipping runs in the background, is capped in memory, and never blocks or breaks the
  integration if the network is unavailable.

<!---->

***

[commits-shield]: https://img.shields.io/github/commit-activity/y/Teslemetry/hacs-teslemetry.svg?style=for-the-badge
[commits]: https://github.com/teslemetry/hacs-teslemetry/commits/main
[discord]: https://discord.gg/7wZwHaZbWD
[discord-shield]: https://img.shields.io/discord/1197069901664358460.svg?style=for-the-badge
[license-shield]: https://img.shields.io/github/license/teslemetry/hacs-teslemetry.svg?style=for-the-badge
[maintenance-shield]: https://img.shields.io/badge/maintainer-Brett%20Adams%20%40Bre77-blue.svg?style=for-the-badge
[releases-shield]: https://img.shields.io/github/release/teslemetry/hacs-teslemetry.svg?style=for-the-badge
[releases]: https://github.com/teslemetry/hacs-teslemetry/releases
