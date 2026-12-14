"""Find and write to the display through the kernel's hidraw interface."""

import os
from pathlib import Path

from . import protocol

VENDOR_ID = 0x1B80
PRODUCTS = {
    0xB53A: "BOREAS P2-62D",
    0xB554: "BOREAS M2-51D",  # untested
}
# The display does not hold a value: it falls back to "---.-" about a second
# after the last packet (seen on the P2-62D), so keep resending well within that.
RESEND_SECONDS = 0.5


class DeviceError(Exception):
    pass


def find(sys_root: Path = Path("/sys/class/hidraw")) -> tuple[Path, str] | None:
    """Return (device node, product name) of the first supported display."""
    for node in sorted(sys_root.glob("hidraw*")):
        try:
            uevent = (node / "device" / "uevent").read_text()
        except OSError:
            continue
        for line in uevent.splitlines():
            if not line.startswith("HID_ID="):
                continue
            _bus, vendor, product = line.removeprefix("HID_ID=").split(":")
            if int(vendor, 16) == VENDOR_ID and int(product, 16) in PRODUCTS:
                return Path("/dev") / node.name, PRODUCTS[int(product, 16)]
    return None


class Display:
    def __init__(self) -> None:
        self._fd: int | None = None
        self.name: str | None = None

    @property
    def is_open(self) -> bool:
        return self._fd is not None

    def open(self) -> None:
        found = find()
        if found is None:
            raise DeviceError("Display not found")
        path, name = found
        try:
            self._fd = os.open(path, os.O_WRONLY)
        except PermissionError:
            raise DeviceError(
                f"No permission to open {path}. Is the udev rule installed?")
        except OSError as error:
            raise DeviceError(f"Cannot open {path}: {error.strerror}")
        self.name = name
        self._write(protocol.init_packet())

    def show(self, frame: protocol.Frame) -> None:
        self._write(protocol.display_packet(frame))

    def _write(self, packet: bytes) -> None:
        if self._fd is None:
            raise DeviceError("Display is not open")
        try:
            # The device has no numbered reports, so hidraw wants a leading 0.
            os.write(self._fd, b"\x00" + packet)
        except OSError as error:
            self.close()
            raise DeviceError(f"Write failed: {error.strerror}")

    def close(self) -> None:
        if self._fd is not None:
            os.close(self._fd)
            self._fd = None
            self.name = None
