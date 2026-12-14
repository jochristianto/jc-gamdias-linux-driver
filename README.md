# Gamdias Display for Linux

An unofficial Linux app for the 4-digit display on GAMDIAS BOREAS CPU coolers.
GAMDIAS ships [Zeus Cast](https://www.gamdias.com/en/software/Zeus-Cast) for
Windows only; this app covers the part of it that drives the digital display.
It is not affiliated with or endorsed by GAMDIAS.

<p align="center">
  <img src="docs/screenshot.png" alt="The settings window, with a live preview of the display" width="420">
</p>

## Features

- CPU temperature, fan speed and GPU temperature, rotating on a timer you set
- Outdoor temperature, clock, date and RAM use, each with its own options
- Celsius or Fahrenheit
- Flashing alert when the CPU passes a temperature you choose
- Top bar icon showing the CPU temperature, with a menu for the common settings
- Background service, with a switch for starting it at login
- Reset to the default settings
- Settings window with a live preview of the display
- No extra runtime: Python and the GTK libraries that Ubuntu already includes

Zeus Cast's RGB lighting and fan curve features are **not** included. This app
only sends readings to the display.

## Screenshots

The window at the top of this page has the live preview and the sensor screens.
Below it are the extra screens (left), and the display, alert,
top bar, service and reset settings (right).

<p align="center">
  <img src="docs/screenshot-more-screens.png" alt="The More screens settings: outdoor temperature, clock, date and RAM" width="49%">
  <img src="docs/screenshot-settings.png" alt="Temperature unit, alert, top bar, background service and reset settings" width="49%">
</p>

## Supported devices

| Device | USB ID | Status |
|--------|--------|--------|
| BOREAS P2-62D | `1b80:b53a` | Developed on Ubuntu 26.04 |
| BOREAS M2-51D | `1b80:b554` | Untested |

Check yours with `lsusb | grep 1b80`.

## Quick start

Requirements: Python 3.11 or later, GTK 4.14 or later and libadwaita 1.5 or
later. Ubuntu 26.04 has all three. Ubuntu 24.04 ships new enough versions but
has not been tested.

```bash
sudo apt install python3-gi gir1.2-gtk-4.0 gir1.2-adw-1   # usually present
sudo apt install gir1.2-ayatanaappindicator3-0.1          # for the top bar icon
./install.sh
```

Then open **Gamdias Display** from the app grid.
The display starts straight away and again each time you log in. To stop it
starting at login, switch off **Start at login** in the app.

**Read the [user guide](docs/USER_GUIDE.md)** for each setting, fan speed setup
and troubleshooting.

## How it works

```
settings window ──writes──▶ config.json ──read by──▶ background service ──▶ display
       ▲                                                     │
       └───────────────── status.json ◀──────────────────────┘
```

The top bar icon is a third process that edits the same `config.json`.

The service reads temperatures and fan speeds from `/sys/class/hwmon`, builds a
64-byte packet and writes it to the display's `/dev/hidraw` node. It resends
the packet twice a second, because the display falls back to `---.-` after about
a second without one. A udev rule
lets the logged-in user write to that node, so nothing runs as root.

## Privacy

The app makes no network requests unless you set a location for the outdoor
temperature. It then sends the city name you search for, and coordinates rounded
to about a kilometre, to [Open-Meteo](https://open-meteo.com/). Weather requests
stop when that screen is off.

## Project layout

| Path | Contents |
|------|----------|
| `gamdias_display/protocol.py` | Packet format |
| `gamdias_display/device.py` | Finding and writing to the display |
| `gamdias_display/sensors.py` | Sensor scanning and auto-detection |
| `gamdias_display/extras.py` | RAM, clock and date readings |
| `gamdias_display/weather.py` | Outdoor temperature |
| `gamdias_display/config.py` | Settings file |
| `gamdias_display/service.py` | Background loop and screen rotation |
| `gamdias_display/gui.py`, `preview.py` | Settings window |
| `gamdias_display/tray.py` | Top bar icon and menu |
| `gamdias_display/system.py` | systemd and process helpers |
| `gamdias_display/cli.py` | Command line |
| `data/` | udev rule, systemd unit, desktop entries, icons |
| `tests/` | Unit tests |

## Development

Run from the source folder, without installing:

```bash
python3 -m unittest discover -s tests   # no hardware needed
python3 -m gamdias_display              # settings window
python3 -m gamdias_display sensors
```

Writing to the display still needs the udev rule, which `install.sh` adds.

## Credits and license

Weather data by [Open-Meteo.com](https://open-meteo.com/) (CC BY 4.0), free for
non-commercial use.

The USB protocol was reverse-engineered from Zeus Cast by
[RiaanAspeling/gamdias-boreas-P2-62D-linux](https://github.com/RiaanAspeling/gamdias-boreas-P2-62D-linux).
This project is a separate Python app, with the packet format and sensor
detection approach taken from that work. The `1b80:b554` device ID was
identified by
[yanfuzhou/gamdias-boreas-cpu-air-cooler-linux-driver](https://github.com/yanfuzhou/gamdias-boreas-cpu-air-cooler-linux-driver).

Licensed under [GPL-3.0-or-later](LICENSE).
