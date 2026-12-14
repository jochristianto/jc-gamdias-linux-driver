"""Readings that do not come from hardware sensors: RAM, clock and date."""

from datetime import datetime
from pathlib import Path

MEMINFO = Path("/proc/meminfo")


def ram(mode: str, meminfo: Path = MEMINFO) -> float | None:
    """Percent used, or GB used or free, matching config.RAM_MODES."""
    try:
        fields = dict(line.split(":", 1) for line in meminfo.read_text().splitlines())
        total = int(fields["MemTotal"].split()[0])  # kB
        available = int(fields["MemAvailable"].split()[0])
        if mode == "used_gb":
            return (total - available) / 1024 ** 2
        if mode == "free_gb":
            return available / 1024 ** 2
        return (total - available) * 100 / total
    except (OSError, ValueError, KeyError, IndexError, ZeroDivisionError):
        return None


def clock(now: datetime, twenty_four_hour: bool) -> int:
    """14:32 becomes 1432. The display has no colon."""
    hour = now.hour if twenty_four_hour else now.hour % 12 or 12
    return hour * 100 + now.minute


def date(now: datetime, month_first: bool) -> int:
    first, second = (now.month, now.day) if month_first else (now.day, now.month)
    return first * 100 + second
