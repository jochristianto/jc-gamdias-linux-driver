# User guide

- [Install](#install)
- [The top bar icon](#the-top-bar-icon)
- [The settings window](#the-settings-window)
- [Set up fan speed](#set-up-fan-speed)
- [Commands](#commands)
- [Settings file](#settings-file)
- [Update or uninstall](#update-or-uninstall)
- [Troubleshooting](#troubleshooting)

## Install

1. Check the display is connected:

   ```bash
   lsusb | grep 1b80
   ```

   You should see `1b80:b53a` (P2-62D) or `1b80:b554` (M2-51D). If not, check
   that the display's USB cable is plugged into the motherboard.

2. From the project folder, run the installer as your normal user (not with
   `sudo`):

   ```bash
   ./install.sh
   ```

   It asks for your password once, to add a udev rule that lets you write to
   the display. Everything else goes in your home folder.

3. Open **Gamdias Display** from the app grid.

The display starts showing your CPU temperature straight away, and will do so
again each time you log in.

## The top bar icon

A thermometer icon near the clock, with the CPU temperature beside it. It starts
when you log in. Click it for:

- the current CPU temperature and fan speed
- which screens the display rotates through (their options are in the settings
  window)
- Celsius or Fahrenheit (this also changes the top bar reading)
- **Flash when the CPU is hot**
- **Show temperature here:** the number beside the icon
- **Drive the display:** start or stop updating the display
- **Settings…:** open the settings window
- **Quit:** remove the icon until you next log in or open the app

Quitting the icon does not stop the display. To keep the icon hidden, switch off
**Show icon in the top bar** in the settings window.

It needs the `gir1.2-ayatanaappindicator3-0.1` package and GNOME's AppIndicator
extension, which Ubuntu enables by default.

## The settings window

Changes are saved as you make them and reach the display within a few seconds.
There is no save button.

### Preview

The black panel at the top mirrors what is being sent to the display. The line
below it says which screen is showing, or why nothing is being sent.

| Indicator | Meaning |
|-----------|---------|
| `CPU` | The number is a CPU temperature |
| `FAN` | The number is a fan speed in RPM |
| `°C` / `°F` | Temperature unit |

A GPU temperature and the [More screens](#more-screens) show with the unit only,
without `CPU` or `FAN`. The display cannot turn every indicator off: it lights
either `°C`/`°F`, or `FAN` with `RPM`.

### Screens

The display rotates through the screens that are switched on, in the order
listed: CPU temperature, fan speed, GPU temperature, then the ones under **More
screens**. Each row shows the current reading. A screen with nothing to show is
skipped.

Use the switch to turn a screen on or off, and click the row to open:

- **Seconds on screen:** how long it stays before the next one.
- **Sensor** (CPU, fan and GPU only): leave on *Automatic*, or pick a specific one. If a sensor you
  picked disappears, the automatic choice is used.

Automatic picks the CPU package temperature, the first spinning motherboard fan
(normally the CPU fan) and the first GPU temperature it finds. If the fan speed
looks wrong, for example it is a case fan, pick another one under **Sensor**.

### More screens

These are off until you switch them on. Open a row for its options.

| Screen | Shows | Options |
|--------|-------|---------|
| Outdoor temperature | `31.0` with `°C` or `°F` | Location, update interval (10 to 120 minutes) |
| Clock | 14:32 as `1432` | 24-hour or 12-hour |
| Date | 14 December as `1412` | Day then month, or month then day |
| RAM | `63` or `12.5` | Percent used, GB used or GB free |

The display has no colon, slash, percent or GB symbol, and no letters.

Below these rows are the options they share:

- **Running text:** slides the switched-on screens from right to left, one after
  another, such as `1432  1412  63`. One full pass takes their turn in the
  rotation, so **Seconds on screen** does not apply to them. Numbers are rounded
  to whole ones, because the decimal point cannot move with the text.
- **Seconds per step:** how fast the text moves, from 0.2 to 0.8. Lower is
  faster.
- **Light FAN and RPM:** off by default, so clock, date, RAM and running text
  light `°C` or `°F`, whichever unit you chose. It is only a light: a clock is
  not a temperature. Switch this on to light `FAN` and `RPM` instead.

#### Set up the outdoor temperature

1. Open the **Outdoor temperature** row.
2. Type a city, such as `Paris` or `Paris, France`, and press Enter. You can
   also type coordinates, such as `48.85, 2.35`.
3. If several places match, pick yours under **Matches**.
4. Switch the screen on.

The service fetches the temperature from [Open-Meteo](https://open-meteo.com/),
which needs no account. Your location is sent there while the screen is on. To
remove it, clear the location field and press Enter.

The display has no minus sign, so the screen is skipped while the temperature is
below zero in your chosen unit. If the connection drops, the last value stays for
up to two hours.

### Display

- **Temperature unit:** Celsius or Fahrenheit.
- **Update readings every:** how often the number changes, from 0.25 to 5
  seconds. It does not affect how steady the display is: the current value is
  resent twice a second.

### Temperature alert

Switch on **Flash when the CPU is hot** and set the limit. When the CPU reaches
it, the display stops rotating and flashes the CPU temperature until it drops
below the limit. This works even if the CPU temperature screen is off.

The limit is always entered in °C, even when the display shows Fahrenheit.

### Top bar

Show or hide the [top bar icon](#the-top-bar-icon), and the temperature beside
it.

### Background service

**Drive the display** starts or stops the service that updates the display.
While on, it keeps running after you close the window and starts at login.
While off, nothing is sent, the preview is blank and the display shows `---.-`.

## Set up fan speed

The display cannot measure anything itself. Fan speed comes from a sensor chip
on your motherboard, and Linux does not always load its driver by default. If
the **Fan speed** row says *No sensor found*, follow these steps.

1. Load the driver. This works on many MSI boards and lasts until reboot:

   ```bash
   sudo modprobe nct6683
   gamdias-display sensors
   ```

2. If the line starting `auto fan_speed` still says `not found`, the driver may
   not recognise your board. Reload it with `force=1`:

   ```bash
   sudo modprobe -r nct6683
   sudo modprobe nct6683 force=1
   gamdias-display sensors
   ```

   The MSI PRO B860-P WIFI needs this.

3. Once a fan appears, load the driver at every boot:

   ```bash
   echo nct6683 | sudo tee /etc/modules-load.d/nct6683.conf
   # only if you needed force=1:
   echo "options nct6683 force=1" | sudo tee /etc/modprobe.d/nct6683.conf
   ```

4. Close and reopen the settings window so it lists the new sensors. The
   service picks them up by itself.

If `nct6683` finds nothing:

- **MSI boards:** try [nct6687d](https://github.com/Fred78290/nct6687d), a
  separate driver. With Secure Boot on, its kernel module has to be signed and
  enrolled.
- **Other boards:** install `lm-sensors` and run `sudo sensors-detect`.

## Commands

| Command | What it does |
|---------|--------------|
| `gamdias-display` | Open the settings window |
| `gamdias-display tray` | Start the top bar icon |
| `gamdias-display sensors` | List every sensor and what Automatic picks |
| `gamdias-display test` | Show sample values on the display |
| `gamdias-display service` | Run the service in the foreground |

To run the test, stop the service first so it does not overwrite the samples:

```bash
systemctl --user stop gamdias-display
gamdias-display test
systemctl --user start gamdias-display
```

The test shows 42.5 °C, 108.5 °F, 1234 RPM and then a flashing 88.8 °C.

If your terminal cannot find `gamdias-display`, log out and back in, or run
`~/.local/bin/gamdias-display`.

## Settings file

Settings are stored in `~/.config/gamdias-display/config.json`. You do not need
to edit it, but you can, which helps on a machine without a desktop. The service
reloads it when it changes. Close the settings window first, or it may overwrite
your edit.

```json
{
  "fahrenheit": false,
  "interval_ms": 1000,
  "alert_enabled": false,
  "alert_celsius": 85,
  "tray_icon": true,
  "tray_label": true,
  "clock_24h": true,
  "date_month_first": false,
  "ram_mode": "percent",
  "extras_fan_icon": false,
  "running_text": false,
  "scroll_ms": 400,
  "weather_place": "",
  "weather_latitude": null,
  "weather_longitude": null,
  "weather_minutes": 15,
  "screens": {
    "cpu_temp":  { "enabled": true,  "seconds": 10, "sensor": null },
    "fan_speed": { "enabled": true,  "seconds": 5,  "sensor": null },
    "gpu_temp":  { "enabled": false, "seconds": 5,  "sensor": null },
    "weather":   { "enabled": false, "seconds": 5 },
    "clock":     { "enabled": false, "seconds": 5 },
    "date":      { "enabled": false, "seconds": 5 },
    "ram":       { "enabled": false, "seconds": 5 }
  }
}
```

| Key | Values |
|-----|--------|
| `interval_ms` | 250 to 5000 |
| `alert_celsius` | 30 to 110 |
| `ram_mode` | `percent`, `used_gb` or `free_gb` |
| `weather_minutes` | 10 to 120 |
| `scroll_ms` | 200 to 800 |
| `seconds` | 1 to 3600 |
| `sensor` | `null` for automatic, or an ID from `gamdias-display sensors` |

Missing or invalid values fall back to the defaults shown above.

## Update or uninstall

After getting new code, run `./install.sh` again. It restarts the service with
the new version.

To remove the app:

```bash
./uninstall.sh
```

Your settings file is kept. If you set up a fan driver, remove it too:

```bash
sudo rm -f /etc/modules-load.d/nct6683.conf /etc/modprobe.d/nct6683.conf
```

## Troubleshooting

Start with the service's status and log:

```bash
systemctl --user status gamdias-display
journalctl --user -u gamdias-display -n 30
```

| What you see | What to do |
|--------------|------------|
| No icon in the top bar | Check **Show icon in the top bar**, then run `gamdias-display tray` and read any error. Check the AppIndicator extension with `gnome-extensions list --enabled`. |
| Outdoor temperature never appears | Read the line under its row. It needs a location and an internet connection, and is skipped below zero. |
| The display shows `---.-` | It is receiving nothing: switch on **Drive the display**, and at least one screen that has something to show. |
| *Display not found* | Run `lsusb \| grep 1b80`. If nothing appears, check the display's USB cable. If the ID is different from the two listed above, the device is not supported. |
| *No permission to open /dev/hidraw…* | Run `./install.sh`, then `sudo udevadm control --reload-rules && sudo udevadm trigger --subsystem-match=hidraw`. If it persists, reboot. |
| *Nothing is being sent to the display* | Switch on **Drive the display**. |
| *No screen is on* | Switch on a screen that has a sensor. |
| *Not installed — run install.sh first* | The window is running from the source folder. Run `./install.sh`. |
| Fan speed missing after a reboot | See [Set up fan speed](#set-up-fan-speed), step 3. |
| Preview looks right but the display does not | Run the test under [Commands](#commands) and note which sample differs. |
