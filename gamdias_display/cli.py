import argparse
import time

from . import __version__, protocol, sensors, service
from .device import RESEND_SECONDS, DeviceError, Display


def list_sensors() -> int:
    found = sensors.scan()
    for source in ("cpu_temp", "gpu_temp", "fan_speed"):
        sensor = sensors.resolve(source, found)
        print(f"auto {source:<10} {sensor.id if sensor else 'not found'}")
    print()
    for sensor in found:
        value = sensor.read()
        unit = "°C" if sensor.kind == "temp" else "RPM"
        shown = "-" if value is None else f"{value:g} {unit}"
        print(f"{sensor.id:<40} {sensor.label:<20} {shown}")
    return 0


def test_display() -> int:
    if service.read_status():
        print("Stop the service first, or it will overwrite the test:\n"
              "  systemctl --user stop gamdias-display")
        return 1
    display = Display()
    try:
        display.open()
        print(f"Connected to {display.name}. Watch the display.")
        for title, frame in (
            ("42.5 °C with CPU icon", protocol.temperature_frame(42.5)),
            ("108.5 °F with CPU icon",
             protocol.temperature_frame(42.5, fahrenheit=True)),
            ("1234 RPM with fan icon", protocol.fan_frame(1234)),
            ("88.8 °C flashing",
             protocol.temperature_frame(88.8, flashing=True)),
        ):
            print(f"  {title}")
            for _ in range(round(3 / RESEND_SECONDS)):
                display.show(frame)
                time.sleep(RESEND_SECONDS)
    except DeviceError as error:
        print(error)
        return 1
    finally:
        display.close()
    print("Done.")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="gamdias-display",
        description="Unofficial Linux app for the GAMDIAS BOREAS digital display.")
    parser.add_argument("--version", action="version", version=__version__)
    parser.add_argument(
        "command", nargs="?", default="gui",
        choices=("gui", "tray", "service", "test", "sensors"),
        help="gui: settings window (default). service: drive the display. "
             "tray: top bar icon. test: show sample values. "
             "sensors: list sensors.")
    command = parser.parse_args(argv).command
    if command == "service":
        return service.Service().run()
    if command == "test":
        return test_display()
    if command == "sensors":
        return list_sensors()
    if command == "tray":
        try:
            from . import tray  # GTK 3, which cannot share a process with the GUI
        except (ImportError, ValueError):
            print("The top bar icon needs gir1.2-ayatanaappindicator3-0.1")
            return 1
        return tray.run()
    from . import gui  # imports GTK, which the other commands do not need
    return gui.run()
