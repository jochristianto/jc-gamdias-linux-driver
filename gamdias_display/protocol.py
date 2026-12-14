"""USB HID packets for the BOREAS 4-digit display.

The protocol was reverse-engineered by
https://github.com/RiaanAspeling/gamdias-boreas-P2-62D-linux

Each packet is 64 bytes, of which the first 13 carry data:

    0-1   header 0x3A 0xB5
    2     command: 0x01 display, 0x20 init
    3-6   digits, leftmost first (0-9, or 0x20 for blank)
    7     decimal point between the third and fourth digit
    8     unit: 1 Celsius, 0 Fahrenheit
    9     CPU icon
    10    mode: 0 temperature, 1 fan
    11    flashing
    12    sum of bytes 0-11, low 8 bits
"""

from dataclasses import dataclass

PACKET_SIZE = 64
BLANK = 0x20

_HEADER = (0x3A, 0xB5)
_CMD_DISPLAY = 0x01
_CMD_INIT = 0x20


@dataclass(frozen=True)
class Frame:
    """What the display shows. The preview in the GUI draws the same object."""

    digits: tuple[int, int, int, int]
    decimal: bool = False
    celsius: bool = False
    cpu_icon: bool = False
    fan: bool = False
    flashing: bool = False


def _digits(value: int, max_blank: int) -> tuple[int, int, int, int]:
    value = max(0, min(value, 9999))
    digits = [value // 1000, value // 100 % 10, value // 10 % 10, value % 10]
    for i in range(max_blank):
        if digits[i] != 0:
            break
        digits[i] = BLANK
    return tuple(digits)


def temperature_frame(celsius_value: float, *, fahrenheit: bool = False,
                      cpu_icon: bool = True, flashing: bool = False) -> Frame:
    value = celsius_value * 9 / 5 + 32 if fahrenheit else celsius_value
    return Frame(digits=_digits(round(value * 10), max_blank=2), decimal=True,
                 celsius=not fahrenheit, cpu_icon=cpu_icon, flashing=flashing)


def fan_frame(rpm: float, *, flashing: bool = False) -> Frame:
    return Frame(digits=_digits(round(rpm), max_blank=3), fan=True,
                 flashing=flashing)


def number_frame(value: float, *, min_digits: int = 1,
                 decimal: bool = False) -> Frame:
    """A plain number, with no light chosen yet.

    The display cannot switch every light off: in temperature mode it lights
    °C or °F, in fan mode FAN and RPM.

    min_digits keeps leading zeros, as in the clock's 00:05.
    """
    if decimal:
        return Frame(digits=_digits(round(value * 10), max_blank=2), decimal=True)
    return Frame(digits=_digits(round(value), max_blank=4 - min_digits))


def scroll_windows(words: list[str]) -> list[tuple[int, int, int, int]]:
    """Each step of some numbers sliding right to left across the display.

    It has no letters or dash, so words may hold digits only. The first step
    shows one digit at the right edge and the last one digit at the left.
    """
    strip = [BLANK] * 3
    for index, word in enumerate(words):
        if index:
            strip += [BLANK] * 2
        strip += [int(character) for character in word]
    strip += [BLANK] * 3
    return [tuple(strip[i:i + 4]) for i in range(len(strip) - 3)]


def _packet(command: int, payload: tuple[int, ...] = ()) -> bytes:
    data = bytearray(PACKET_SIZE)
    data[0:2] = _HEADER
    data[2] = command
    data[3:3 + len(payload)] = payload
    data[12] = sum(data[:12]) & 0xFF
    return bytes(data)


def init_packet() -> bytes:
    return _packet(_CMD_INIT)


def display_packet(frame: Frame) -> bytes:
    return _packet(_CMD_DISPLAY, (
        *frame.digits,
        int(frame.decimal),
        int(frame.celsius),
        int(frame.cpu_icon),
        int(frame.fan),
        int(frame.flashing),
    ))
