# Lennox S30 / E30 Local Plugin for Universal Devices eisy (PG3x)

Local LAN control for Lennox S30 and E30 smart thermostats using `lennoxs30api` — no cloud account required.

## Features

- Local monitoring of zone temperature, humidity, HVAC mode, fan mode, and setpoints
- Control Heat Setpoint (`SET_HSP`), Cool Setpoint (`SET_CSP`), HVAC Mode (`SET_MODE`), and Fan Mode (`SET_FAN`)

## Configuration

The plugin automatically pre-populates the required custom parameter on startup. On the **Configuration** tab in eisy-ui (PG3x), enter your value for:

* `thermostat_ip` : Local IP address of your Lennox S30/E30 thermostat

Click **Save Changes**, then **Restart** the plugin.

## Notes
- `requirements.txt` pins `aiohttp==3.9.5` because newer `aiohttp` versions reject duplicate `Transfer-Encoding` / `Content-Length` headers sent by some Lennox E30 firmware.
- Commands may take a few seconds to reflect in `eisy-ui` while the thermostat processes override schedules.

## Disclaimer
Free community hobby project provided as-is without warranty.
