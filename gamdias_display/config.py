"""Settings shared by the GUI (which writes them) and the service (which reads them)."""

import json
import os
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from pathlib import Path

HARDWARE_SOURCES = ("cpu_temp", "fan_speed", "gpu_temp")  # read from sensors
SOURCES = (*HARDWARE_SOURCES, "weather", "clock", "date", "ram")
RAM_MODES = ("percent", "used_gb", "free_gb")
SOURCE_TITLES = {
    "cpu_temp": "CPU temperature",
    "fan_speed": "Fan speed",
    "gpu_temp": "GPU temperature",
    "weather": "Outdoor temperature",
    "clock": "Clock",
    "date": "Date",
    "ram": "RAM",
}


@dataclass
class Screen:
    enabled: bool = True
    seconds: int = 5
    sensor: str | None = None  # None means auto-detect


def _default_screens() -> dict[str, Screen]:
    return {
        "cpu_temp": Screen(seconds=10),
        "fan_speed": Screen(seconds=5),
        "gpu_temp": Screen(enabled=False),
        "weather": Screen(enabled=False),
        "clock": Screen(enabled=False),
        "date": Screen(enabled=False),
        "ram": Screen(enabled=False),
    }


@dataclass
class Config:
    fahrenheit: bool = False
    interval_ms: int = 1000
    alert_enabled: bool = False
    alert_celsius: int = 85
    tray_icon: bool = True
    tray_label: bool = True  # CPU temperature next to the top bar icon
    clock_24h: bool = True
    date_month_first: bool = False
    ram_mode: str = "percent"  # one of RAM_MODES
    extras_fan_icon: bool = False  # FAN light instead of °C/°F on clock, date, RAM
    running_text: bool = False  # slide the non-hardware screens across the display
    scroll_ms: int = 400  # time per step of the running text
    weather_place: str = ""
    weather_latitude: float | None = None
    weather_longitude: float | None = None
    weather_minutes: int = 15
    screens: dict[str, Screen] = field(default_factory=_default_screens)


def path() -> Path:
    base = os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config"
    return Path(base) / "gamdias-display" / "config.json"


def _number(value, default: int, low: int, high: int) -> int:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return default
    return int(max(low, min(value, high)))


def _flag(value, default: bool) -> bool:
    return value if isinstance(value, bool) else default


def _coordinate(value, limit: int) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value) if -limit <= value <= limit else None


def from_dict(data) -> Config:
    """Build a Config, falling back to defaults for anything missing or invalid."""
    config = Config()
    if not isinstance(data, dict):
        return config
    config.fahrenheit = _flag(data.get("fahrenheit"), config.fahrenheit)
    config.interval_ms = _number(data.get("interval_ms"), config.interval_ms, 250, 5000)
    config.alert_enabled = _flag(data.get("alert_enabled"), config.alert_enabled)
    config.alert_celsius = _number(data.get("alert_celsius"), config.alert_celsius, 30, 110)
    config.tray_icon = _flag(data.get("tray_icon"), config.tray_icon)
    config.tray_label = _flag(data.get("tray_label"), config.tray_label)
    config.clock_24h = _flag(data.get("clock_24h"), config.clock_24h)
    config.date_month_first = _flag(data.get("date_month_first"), config.date_month_first)
    if data.get("ram_mode") in RAM_MODES:
        config.ram_mode = data["ram_mode"]
    config.extras_fan_icon = _flag(data.get("extras_fan_icon"), config.extras_fan_icon)
    config.running_text = _flag(data.get("running_text"), config.running_text)
    # The display blanks after about a second without a packet.
    config.scroll_ms = _number(data.get("scroll_ms"), config.scroll_ms, 200, 800)
    place = data.get("weather_place")
    config.weather_place = place if isinstance(place, str) else ""
    config.weather_latitude = _coordinate(data.get("weather_latitude"), 90)
    config.weather_longitude = _coordinate(data.get("weather_longitude"), 180)
    config.weather_minutes = _number(data.get("weather_minutes"), config.weather_minutes, 10, 120)
    screens = data.get("screens")
    if isinstance(screens, dict):
        for source, screen in config.screens.items():
            entry = screens.get(source)
            if not isinstance(entry, dict):
                continue
            screen.enabled = _flag(entry.get("enabled"), screen.enabled)
            screen.seconds = _number(entry.get("seconds"), screen.seconds, 1, 3600)
            sensor = entry.get("sensor")
            screen.sensor = sensor if isinstance(sensor, str) else None
    return config


def load(file: Path | None = None) -> Config:
    try:
        return from_dict(json.loads((file or path()).read_text()))
    except (OSError, ValueError):
        return Config()


def write_json(file: Path, data: dict) -> None:
    """Replace the file in one step so a reader never sees half of it."""
    file.parent.mkdir(parents=True, exist_ok=True)
    temporary = file.with_name(f"{file.name}.{os.getpid()}.tmp")
    temporary.write_text(json.dumps(data, indent=2) + "\n")
    temporary.replace(file)


def save(config: Config, file: Path | None = None) -> None:
    write_json(file or path(), asdict(config))


def update(change: Callable[[Config], None], file: Path | None = None) -> Config:
    """Apply one change to the settings on disk.

    The window and the top bar menu both edit the file, so neither may write
    back a copy it loaded earlier.
    """
    config = load(file)
    change(config)
    save(config, file)
    return config


def stamp(file: Path | None = None) -> int | None:
    """Changes whenever the settings file does."""
    try:
        return (file or path()).stat().st_mtime_ns
    except OSError:
        return None
