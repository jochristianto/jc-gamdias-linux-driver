"""Talking to the rest of the desktop. Used by the window and the top bar icon."""

import os
import subprocess
import sys
from pathlib import Path

import gi
from gi.repository import Gio, GLib

from . import APP_ID, SERVICE_NAME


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


def login_enabled() -> bool:
    return _systemctl("is-enabled", SERVICE_NAME).returncode == 0


def _run(*args: str) -> str | None:
    """Run a systemctl command. Returns an error message if it fails."""
    result = _systemctl(*args)
    if result.returncode == 0:
        return None
    lines = result.stderr.strip().splitlines()
    return lines[-1] if lines else "systemctl failed"


def set_service(wanted: bool) -> str | None:
    """Start or stop the service now. Returns an error message."""
    return _run("start" if wanted else "stop", SERVICE_NAME)


def tray_autostart_path() -> Path:
    base = os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config"
    return Path(base) / "autostart" / f"{APP_ID}.Tray.desktop"


def _set_tray_autostart(wanted: bool) -> None:
    """Hidden=true is how a desktop entry is told not to start at login."""
    entry = tray_autostart_path()
    if not entry.exists():  # installed without the top bar icon
        return
    lines = [line for line in entry.read_text().splitlines()
             if not line.startswith("Hidden=")]
    if not wanted:
        lines.append("Hidden=true")
    entry.write_text("\n".join(lines) + "\n")


def set_login(wanted: bool) -> str | None:
    """Whether the service and the top bar icon start at login.

    Does not start or stop anything now. Returns an error message.
    """
    error = _run("enable" if wanted else "disable", SERVICE_NAME)
    if error:
        return error
    try:
        _set_tray_autostart(wanted)
    except OSError as failure:
        return f"Could not change the top bar icon: {failure.strerror}"
    return None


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
