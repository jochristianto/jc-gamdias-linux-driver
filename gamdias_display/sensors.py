"""Temperature and fan sensors from hwmon (plus nvidia-smi for NVIDIA GPUs)."""

import shutil
import subprocess
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

HWMON_ROOT = Path("/sys/class/hwmon")
NVIDIA_ID = "nvidia/gpu/temp"

_CPU_CHIPS = ("k10temp", "zenpower", "coretemp", "cpu_thermal", "acpitz")
_CPU_LABELS = ("Package id 0", "Tctl", "Tdie")
_GPU_CHIPS = ("amdgpu", "nouveau", "i915", "xe")
_BOARD_FAN_CHIPS = ("nct", "it8", "asus", "dell", "thinkpad", "f71")


@dataclass(frozen=True)
class Sensor:
    id: str      # "chip/device/channel", stable across reboots
    chip: str
    label: str
    kind: str    # "temp" or "fan"
    reader: Callable[[], float | None]

    def read(self) -> float | None:
        return self.reader()

    @property
    def title(self) -> str:
        return f"{self.chip} · {self.label}"


def format_temperature(celsius: float, fahrenheit: bool, decimals: int = 1) -> str:
    value = celsius * 9 / 5 + 32 if fahrenheit else celsius
    return f"{value:.{decimals}f} °{'F' if fahrenheit else 'C'}"


def _hwmon_reader(path: Path, scale: float) -> Callable[[], float | None]:
    def read() -> float | None:
        try:
            return int(path.read_text()) / scale
        except (OSError, ValueError):
            return None
    return read


def _read_nvidia() -> float | None:
    try:
        out = subprocess.run(
            ["nvidia-smi", "--query-gpu=temperature.gpu",
             "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=2, check=True)
        return float(out.stdout.splitlines()[0])
    except (OSError, subprocess.SubprocessError, ValueError, IndexError):
        return None


def _natural_key(path: Path) -> tuple[int, str]:
    digits = "".join(c for c in path.name.split("_")[0] if c.isdigit())
    return int(digits or 0), path.name


def scan(root: Path = HWMON_ROOT) -> list[Sensor]:
    sensors = []
    for hwmon in sorted(root.glob("hwmon*"), key=_natural_key):
        try:
            chip = (hwmon / "name").read_text().strip()
        except OSError:
            continue
        device = hwmon / "device"
        device_name = device.resolve().name if device.exists() else "virtual"
        for kind, scale in (("temp", 1000.0), ("fan", 1.0)):
            for path in sorted(hwmon.glob(f"{kind}*_input"), key=_natural_key):
                channel = path.name.removesuffix("_input")
                try:
                    label = (hwmon / f"{channel}_label").read_text().strip()
                except OSError:
                    label = channel
                sensors.append(Sensor(
                    f"{chip}/{device_name}/{channel}", chip, label, kind,
                    _hwmon_reader(path, scale)))
    if root == HWMON_ROOT and shutil.which("nvidia-smi"):
        sensors.append(Sensor(NVIDIA_ID, "nvidia", "GPU", "temp", _read_nvidia))
    return sensors


def _detect_cpu(sensors: list[Sensor]) -> Sensor | None:
    for chip in _CPU_CHIPS:
        temps = [s for s in sensors if s.kind == "temp" and s.chip == chip]
        if temps:
            return next((s for s in temps if s.label in _CPU_LABELS), temps[0])
    return None


def _detect_gpu(sensors: list[Sensor]) -> Sensor | None:
    for chip in ("nvidia", *_GPU_CHIPS):
        for s in sensors:
            if s.kind == "temp" and s.chip == chip:
                return s
    return None


def _detect_fan(sensors: list[Sensor]) -> Sensor | None:
    # A motherboard chip's first spinning fan is normally the CPU fan.
    spinning = [s for s in sensors if s.kind == "fan" and (s.read() or 0) > 0]
    for s in spinning:
        if s.chip.startswith(_BOARD_FAN_CHIPS):
            return s
    return spinning[0] if spinning else None


_DETECTORS = {
    "cpu_temp": _detect_cpu,
    "gpu_temp": _detect_gpu,
    "fan_speed": _detect_fan,
}
KIND_FOR_SOURCE = {"cpu_temp": "temp", "gpu_temp": "temp", "fan_speed": "fan"}


def resolve(source: str, sensors: list[Sensor],
            chosen_id: str | None = None) -> Sensor | None:
    """The sensor the user chose, or the auto-detected one."""
    if chosen_id:
        for s in sensors:
            if s.id == chosen_id and s.kind == KIND_FOR_SOURCE[source]:
                return s
    return _DETECTORS[source](sensors)
