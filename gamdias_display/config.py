"""Settings shared by the GUI (which writes them) and the service (which reads them)."""

import json
import os
from dataclasses import asdict, dataclass, field
from pathlib import Path

SOURCES = ("cpu_temp", "fan_speed", "gpu_temp")
SOURCE_TITLES = {
    "cpu_temp": "CPU temperature",
    "fan_speed": "Fan speed",
    "gpu_temp": "GPU temperature",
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
    }


@dataclass
class Config:
    fahrenheit: bool = False
    interval_ms: int = 1000
    alert_enabled: bool = False
    alert_celsius: int = 85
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


def from_dict(data) -> Config:
    """Build a Config, falling back to defaults for anything missing or invalid."""
    config = Config()
    if not isinstance(data, dict):
        return config
    config.fahrenheit = _flag(data.get("fahrenheit"), config.fahrenheit)
    config.interval_ms = _number(data.get("interval_ms"), config.interval_ms, 250, 5000)
    config.alert_enabled = _flag(data.get("alert_enabled"), config.alert_enabled)
    config.alert_celsius = _number(data.get("alert_celsius"), config.alert_celsius, 30, 110)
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
