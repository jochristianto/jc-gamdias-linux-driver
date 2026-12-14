"""An on-screen copy of the 4-digit display."""

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
gi.require_version("Gsk", "4.0")
gi.require_version("Graphene", "1.0")
from gi.repository import Gdk, GLib, Graphene, Gsk, Gtk, Pango  # noqa: E402

from .protocol import BLANK  # noqa: E402

SEGMENTS = ("abcdef", "bc", "abdeg", "abcdg", "bcfg",
            "acdfg", "acdefg", "abc", "abcdefg", "abcdfg")


def _rgba(red: float, green: float, blue: float, alpha: float = 1.0) -> Gdk.RGBA:
    color = Gdk.RGBA()
    color.red, color.green, color.blue, color.alpha = red, green, blue, alpha
    return color


PANEL = _rgba(0.07, 0.07, 0.08)
LIT = _rgba(0.95, 0.97, 1.0)
DIM = _rgba(1.0, 1.0, 1.0, 0.07)


class Preview(Gtk.Widget):
    def __init__(self) -> None:
        super().__init__(height_request=170, hexpand=True)
        self._frame: dict | None = None
        self._blink_off = False
        GLib.timeout_add(500, self._blink)

    def set_frame(self, frame: dict | None) -> None:
        if frame != self._frame:
            self._frame = frame
            self.queue_draw()

    def _blink(self) -> bool:
        flashing = bool(self._frame and self._frame["flashing"])
        off = flashing and not self._blink_off
        if off != self._blink_off:
            self._blink_off = off
            self.queue_draw()
        return True

    def do_snapshot(self, snapshot) -> None:
        width, height = self.get_width(), self.get_height()
        panel_width = min(width, 420)
        left = (width - panel_width) / 2
        self._fill_rect(snapshot, left, 0, panel_width, height, 14, PANEL)

        frame = None if self._blink_off else self._frame
        digit_w, digit_h, gap = 46, 84, 20
        x = left + (panel_width - 4 * digit_w - 3 * gap) / 2
        y = 30
        for index in range(4):
            value = frame["digits"][index] if frame else BLANK
            lit = "" if value == BLANK else SEGMENTS[value]
            self._digit(snapshot, x + index * (digit_w + gap), y,
                        digit_w, digit_h, lit)

        dot_x = x + 3 * digit_w + 2.5 * gap
        self._fill_rect(snapshot, dot_x - 4, y + digit_h - 8, 8, 8, 4,
                        LIT if frame and frame["decimal"] else DIM)

        is_temperature = bool(frame) and not frame["fan"]
        icons = (
            ("CPU", bool(frame) and frame["cpu_icon"]),
            ("FAN", bool(frame) and frame["fan"]),
            ("°C", is_temperature and frame["celsius"]),
            ("°F", is_temperature and not frame["celsius"]),
        )
        for index, (text, on) in enumerate(icons):
            self._label(snapshot, text,
                        left + panel_width * (index + 0.5) / len(icons),
                        height - 36, LIT if on else DIM)

    def _fill_rect(self, snapshot, x, y, width, height, radius, color) -> None:
        rounded = Gsk.RoundedRect()
        rounded.init_from_rect(Graphene.Rect().init(x, y, width, height), radius)
        builder = Gsk.PathBuilder.new()
        builder.add_rounded_rect(rounded)
        snapshot.append_fill(builder.to_path(), Gsk.FillRule.WINDING, color)

    def _digit(self, snapshot, x, y, width, height, lit) -> None:
        t = 9  # segment thickness
        mid = height / 2
        for name, (x1, y1, x2, y2) in {
            "a": (0, 0, width, 0), "g": (0, mid, width, mid),
            "d": (0, height, width, height),
            "f": (0, 0, 0, mid), "b": (width, 0, width, mid),
            "e": (0, mid, 0, height), "c": (width, mid, width, height),
        }.items():
            h = t / 2
            if y1 == y2:  # horizontal hexagon
                points = [(x1 + 1, y1), (x1 + h + 1, y1 - h), (x2 - h - 1, y1 - h),
                          (x2 - 1, y1), (x2 - h - 1, y1 + h), (x1 + h + 1, y1 + h)]
            else:
                points = [(x1, y1 + 1), (x1 + h, y1 + h + 1), (x1 + h, y2 - h - 1),
                          (x1, y2 - 1), (x1 - h, y2 - h - 1), (x1 - h, y1 + h + 1)]
            builder = Gsk.PathBuilder.new()
            builder.move_to(x + points[0][0], y + points[0][1])
            for px, py in points[1:]:
                builder.line_to(x + px, y + py)
            builder.close()
            snapshot.append_fill(builder.to_path(), Gsk.FillRule.WINDING,
                                 LIT if name in lit else DIM)

    def _label(self, snapshot, text, center_x, y, color) -> None:
        layout = self.create_pango_layout(text)
        layout.set_font_description(Pango.FontDescription("Sans Bold 12"))
        width, _height = layout.get_pixel_size()
        snapshot.save()
        snapshot.translate(Graphene.Point().init(center_x - width / 2, y))
        snapshot.append_layout(layout, color)
        snapshot.restore()
