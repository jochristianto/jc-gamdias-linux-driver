"""The background loop that reads sensors and updates the display."""

import json
import os
import signal
import threading
import time
from dataclasses import asdict
from pathlib import Path

from . import config as configuration
from . import protocol, sensors
from .device import DeviceError, Display

RESCAN_SECONDS = 10


def status_path() -> Path:
    base = os.environ.get("XDG_RUNTIME_DIR") or f"/tmp/gamdias-{os.getuid()}"
    return Path(base) / "gamdias-display" / "status.json"


class Rotation:
    """Cycles through the screens that currently have a reading."""

    def __init__(self) -> None:
        self.current: str | None = None
        self.since = 0.0

    def pick(self, durations: dict[str, int], now: float) -> str | None:
        """durations: screen name -> seconds, in display order."""
        order = list(durations)
        if not order:
            self.current = None
        elif self.current not in durations:
            self.current, self.since = order[0], now
        elif now - self.since >= durations[self.current]:
            self.current = order[(order.index(self.current) + 1) % len(order)]
            self.since = now
        return self.current


def compose(config: configuration.Config, readings: dict[str, float],
            rotation: Rotation, now: float) -> tuple[str, protocol.Frame] | None:
    """Decide what to show. readings holds only the sensors that worked."""
    cpu = readings.get("cpu_temp")
    alerting = (config.alert_enabled and cpu is not None
                and cpu >= config.alert_celsius)
    if alerting:
        source = "cpu_temp"
    else:
        source = rotation.pick(
            {name: screen.seconds for name, screen in config.screens.items()
             if screen.enabled and name in readings},
            now)
    if source is None:
        return None
    value = readings[source]
    if source == "fan_speed":
        return source, protocol.fan_frame(value)
    return source, protocol.temperature_frame(
        value, fahrenheit=config.fahrenheit,
        cpu_icon=source == "cpu_temp", flashing=alerting)


class Service:
    def __init__(self) -> None:
        self.display = Display()
        self.rotation = Rotation()
        self.config = configuration.Config()
        self._config_stamp: int | None = None
        self._sensors: list[sensors.Sensor] = []
        self._chosen: dict[str, sensors.Sensor] = {}
        self._scanned = float("-inf")
        self._last_message = None

    def _reload_config(self) -> None:
        try:
            stamp = configuration.path().stat().st_mtime_ns
        except OSError:
            stamp = None
        if stamp != self._config_stamp:
            self._config_stamp = stamp
            self.config = configuration.load()
            self._scanned = float("-inf")  # sensor choice may have changed

    def _read_sensors(self, now: float) -> dict[str, float]:
        alert_needs_cpu = self.config.alert_enabled
        wanted = [name for name, screen in self.config.screens.items()
                  if screen.enabled or (name == "cpu_temp" and alert_needs_cpu)]
        missing = any(name not in self._chosen for name in wanted)
        age = now - self._scanned
        if age == float("inf") or (missing and age >= RESCAN_SECONDS):
            self._scanned = now
            self._sensors = sensors.scan()
            self._chosen = {}
            for name in configuration.SOURCES:
                sensor = sensors.resolve(name, self._sensors,
                                         self.config.screens[name].sensor)
                if sensor:
                    self._chosen[name] = sensor
        readings = {}
        for name in wanted:
            sensor = self._chosen.get(name)
            value = sensor.read() if sensor else None
            if value is not None:
                readings[name] = value
            elif sensor:
                del self._chosen[name]  # it vanished; look for it again later
        return readings

    def tick(self, now: float) -> dict:
        """Run one update and return the status to publish."""
        self._reload_config()
        shown = compose(self.config, self._read_sensors(now), self.rotation, now)
        error = None
        try:
            if not self.display.is_open:
                self.display.open()
            if shown:
                self.display.show(shown[1])
        except DeviceError as failure:
            error = str(failure)
        return {
            "time": time.time(),
            "interval_ms": self.config.interval_ms,
            "connected": self.display.is_open,
            "device": self.display.name,
            "error": error,
            "source": shown[0] if shown else None,
            "frame": asdict(shown[1]) if shown else None,
        }

    def run(self) -> int:
        stop = threading.Event()
        for number in (signal.SIGINT, signal.SIGTERM):
            signal.signal(number, lambda *_: stop.set())
        try:
            while not stop.is_set():
                status = self.tick(time.monotonic())
                message = status["error"] or f"Connected to {status['device']}"
                if message != self._last_message:
                    self._last_message = message
                    print(message, flush=True)
                configuration.write_json(status_path(), status)
                stop.wait(self.config.interval_ms / 1000)
        finally:
            self.display.close()
            status_path().unlink(missing_ok=True)
        return 0


def read_status() -> dict | None:
    """The running service's latest status, or None if it is not running."""
    try:
        status = json.loads(status_path().read_text())
        max_age = status["interval_ms"] / 1000 * 2 + 3
        if time.time() - status["time"] > max_age:
            return None
        return status
    except (OSError, ValueError, KeyError, TypeError):
        return None
