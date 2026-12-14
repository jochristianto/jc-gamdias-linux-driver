"""Talking to the rest of the desktop. Used by the window and the top bar icon."""

import subprocess
import sys
from pathlib import Path

import gi
from gi.repository import Gio, GLib

from . import SERVICE_NAME


def _systemctl(*args: str) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(["systemctl", "--user", *args],
                              capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.TimeoutExpired) as error:
        return subprocess.CompletedProcess(args, 1, "", str(error))


def service_installed() -> bool:
    return _systemctl("cat", SERVICE_NAME).returncode == 0


def service_active() -> bool:
    return _systemctl("is-active", SERVICE_NAME).returncode == 0


def set_service(wanted: bool) -> str | None:
    """Start or stop the service, now and at login. Returns an error message."""
    result = _systemctl("enable" if wanted else "disable", "--now", SERVICE_NAME)
    if result.returncode == 0:
        return None
    lines = result.stderr.strip().splitlines()
    return lines[-1] if lines else "systemctl failed"


def tray_available() -> bool:
    return bool(gi.Repository.get_default().enumerate_versions("AyatanaAppIndicator3"))


def launch(command: str) -> None:
    """Run another part of this app in its own process."""
    launcher = Gio.SubprocessLauncher.new(Gio.SubprocessFlags.NONE)
    launcher.setenv("PYTHONPATH", str(Path(__file__).resolve().parents[1]), True)
    try:
        launcher.spawnv([sys.executable, "-P", "-m", "gamdias_display", command])
    except GLib.Error as error:
        print(f"Could not start {command}: {error.message}", file=sys.stderr)
