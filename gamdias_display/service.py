"""The background loop that reads sensors and updates the display."""

import json
import os
import signal
import threading
import time
from dataclasses import asdict, replace
from datetime import datetime
from pathlib import Path

from . import config as configuration
from . import extras, protocol, sensors, weather
from .device import RESEND_SECONDS, DeviceError, Display

RESCAN_SECONDS = 10
TICKER = "ticker"  # the running text, as a screen in the rotation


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


def _showable(name: str, value: float, config: configuration.Config) -> bool:
    """The display has no minus sign, so a freezing day cannot be shown."""
    if name != "weather":
        return True
    shown = value * 9 / 5 + 32 if config.fahrenheit else value
    return round(shown, 1) >= 0


def _indicator(config: configuration.Config) -> dict[str, bool]:
    """The light beside a number that is not a sensor reading. One is always on."""
    if config.extras_fan_icon:
        return {"fan": True}
    return {"celsius": not config.fahrenheit}


def _word(source: str, value: float, config: configuration.Config) -> str:
    """A reading as running text. Whole numbers: the decimal point cannot move."""
    if source == "weather" and config.fahrenheit:
        value = value * 9 / 5 + 32
    width = 1
    if source == "date" or (source == "clock" and config.clock_24h):
        width = 4
    elif source == "clock":
        width = 3
    return f"{max(0, min(round(value), 9999)):0{width}d}"


def _number(source: str, value: float,
            config: configuration.Config) -> protocol.Frame:
    """Clock, date and RAM."""
    if source == "clock":
        return protocol.number_frame(value, min_digits=4 if config.clock_24h else 3)
    if source == "date":
        return protocol.number_frame(value, min_digits=4)
    return protocol.number_frame(value, decimal=config.ram_mode != "percent")


def _frame(source: str, value: float, config: configuration.Config,
           flashing: bool) -> protocol.Frame:
    if source == "fan_speed":
        return protocol.fan_frame(value)
    if source in ("clock", "date", "ram"):
        return replace(_number(source, value, config), **_indicator(config))
    return protocol.temperature_frame(
        value, fahrenheit=config.fahrenheit,
        cpu_icon=source == "cpu_temp", flashing=flashing)


def compose(config: configuration.Config, readings: dict[str, float],
            rotation: Rotation, now: float) -> tuple[str, protocol.Frame] | None:
    """Decide what to show. readings holds only the sensors that worked."""
    cpu = readings.get("cpu_temp")
    alerting = (config.alert_enabled and cpu is not None
                and cpu >= config.alert_celsius)
    if alerting:
        return "cpu_temp", _frame("cpu_temp", cpu, config, True)

    durations, words = {}, []
    for name, screen in config.screens.items():
        if not (screen.enabled and name in readings
                and _showable(name, readings[name], config)):
            continue
        if config.running_text and name not in configuration.HARDWARE_SOURCES:
            words.append(_word(name, readings[name], config))
        else:
            durations[name] = screen.seconds
    windows = protocol.scroll_windows(words) if words else []
    if windows:
        durations[TICKER] = len(windows) * config.scroll_ms / 1000

    source = rotation.pick(durations, now)
    if source is None:
        return None
    if source == TICKER:
        # Counted in milliseconds so that rounding does not repeat a step.
        step = int((now - rotation.since) * 1000 + 1) // config.scroll_ms
        return source, protocol.Frame(digits=windows[min(step, len(windows) - 1)],
                                      **_indicator(config))
    return source, _frame(source, readings[source], config, False)


class Service:
    def __init__(self) -> None:
        self.display = Display()
        self.rotation = Rotation()
        self.config = configuration.Config()
        self._config_stamp: int | None = None
        self._sensors: list[sensors.Sensor] = []
        self._chosen: dict[str, sensors.Sensor] = {}
        self._scanned = float("-inf")
        self._readings: dict[str, float] = {}
        self._read_at = float("-inf")
        self._last_message = None
        self.weather = weather.Weather()
        self._outdoor: float | None = None
        self.period = RESEND_SECONDS  # until the next tick

    def _reload_config(self) -> None:
        stamp = configuration.stamp()
        if stamp != self._config_stamp:
            self._config_stamp = stamp
            self.config = configuration.load()
            self._scanned = float("-inf")  # sensor choice may have changed
            self._read_at = float("-inf")  # apply the change straight away

    def _read_sensors(self, now: float) -> dict[str, float]:
        alert_needs_cpu = self.config.alert_enabled
        wanted = [name for name in configuration.HARDWARE_SOURCES
                  if self.config.screens[name].enabled
                  or (name == "cpu_temp" and alert_needs_cpu)]
        missing = any(name not in self._chosen for name in wanted)
        age = now - self._scanned
        if age == float("inf") or (missing and age >= RESCAN_SECONDS):
            self._scanned = now
            self._sensors = sensors.scan()
            self._chosen = {}
            for name in configuration.HARDWARE_SOURCES:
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

    def _read_extras(self) -> dict[str, float]:
        config, today = self.config, datetime.now()
        readings = {}
        self._outdoor = None
        if (config.screens["weather"].enabled and config.weather_latitude is not None
                and config.weather_longitude is not None):
            self._outdoor = self.weather.celsius(
                config.weather_latitude, config.weather_longitude,
                config.weather_minutes)
            readings["weather"] = self._outdoor
        if config.screens["clock"].enabled:
            readings["clock"] = extras.clock(today, config.clock_24h)
        if config.screens["date"].enabled:
            readings["date"] = extras.date(today, config.date_month_first)
        if config.screens["ram"].enabled:
            readings["ram"] = extras.ram(config.ram_mode)
        return {name: value for name, value in readings.items() if value is not None}

    def tick(self, now: float) -> dict:
        """Send the current screen and return the status to publish.

        Called more often than readings are refreshed, because the display needs
        a steady stream of packets.
        """
        self._reload_config()
        if now - self._read_at >= self.config.interval_ms / 1000:
            self._read_at = now
            self._readings = self._read_sensors(now) | self._read_extras()
        shown = compose(self.config, self._readings, self.rotation, now)
        self.period = min(RESEND_SECONDS, self.config.interval_ms / 1000)
        if shown and shown[0] == TICKER:
            self.period = self.config.scroll_ms / 1000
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
            "weather": {"celsius": self._outdoor, "error": self.weather.error},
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
                stop.wait(self.period)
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
