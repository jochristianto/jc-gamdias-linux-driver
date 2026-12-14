"""Settings window. It edits the config file; the service does the display work."""

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, GLib, Gtk  # noqa: E402

from . import APP_ID, config as configuration, sensors, service, system  # noqa: E402
from .preview import Preview  # noqa: E402


def _reading_text(sensor: sensors.Sensor | None, fahrenheit: bool) -> str:
    value = sensor.read() if sensor else None
    if value is None:
        return "No sensor found — this screen is skipped"
    if sensor.kind == "fan":
        return f"Now {value:.0f} RPM"
    return f"Now {sensors.format_temperature(value, fahrenheit)}"


class Window(Adw.ApplicationWindow):
    def __init__(self, app: Adw.Application) -> None:
        super().__init__(application=app, title="Gamdias Display",
                         default_width=520, default_height=860)
        self.config = configuration.load()
        self._stamp = configuration.stamp()
        self._syncing = False  # true while widgets are being set from the file
        self._ticks = 0
        self.sensors = sensors.scan()
        self.screen_rows: dict[str, Adw.ExpanderRow] = {}
        self.screen_widgets: dict[str, tuple] = {}

        page = Adw.PreferencesPage()
        page.add(self._preview_group())
        page.add(self._screens_group())
        page.add(self._display_group())
        page.add(self._alert_group())
        if system.tray_available():
            page.add(self._tray_group())
        page.add(self._service_group())

        self.has_tray = system.tray_available()
        self.toasts = Adw.ToastOverlay(child=page)
        view = Adw.ToolbarView(content=self.toasts)
        view.add_top_bar(Adw.HeaderBar())
        self.set_content(view)

        self._refresh()
        self._timer = GLib.timeout_add(500, self._refresh)
        self.connect("close-request", self._on_close)

    def _on_close(self, _window) -> bool:
        GLib.source_remove(self._timer)
        return False

    # Layout

    def _preview_group(self) -> Adw.PreferencesGroup:
        group = Adw.PreferencesGroup()
        self.preview = Preview()
        self.status = Gtk.Label(wrap=True, margin_top=10, justify=Gtk.Justification.CENTER)
        self.status.add_css_class("dim-label")
        group.add(self.preview)
        group.add(self.status)
        return group

    def _screens_group(self) -> Adw.PreferencesGroup:
        group = Adw.PreferencesGroup(
            title="Screens",
            description="The display rotates through the screens that are on.")
        for name, screen in self.config.screens.items():
            row = Adw.ExpanderRow(title=configuration.SOURCE_TITLES[name])
            switch = Gtk.Switch(active=screen.enabled, valign=Gtk.Align.CENTER)
            switch.connect("notify::active", self._on_enabled, name)
            row.add_suffix(switch)

            seconds = Adw.SpinRow.new_with_range(1, 3600, 1)
            seconds.set_title("Seconds on screen")
            seconds.set_value(screen.seconds)
            seconds.connect("notify::value", self._on_seconds, name)
            row.add_row(seconds)

            sensor_row, ids = self._sensor_row(name, screen.sensor)
            row.add_row(sensor_row)
            self.screen_widgets[name] = (switch, seconds, sensor_row, ids)
            group.add(row)
            self.screen_rows[name] = row
        return group

    def _sensor_row(self, name: str, chosen: str | None) -> tuple[Adw.ComboRow, list]:
        choices = [s for s in self.sensors
                   if s.kind == sensors.KIND_FOR_SOURCE[name]]
        auto = sensors.resolve(name, self.sensors)
        titles = [f"Automatic ({auto.title})" if auto else "Automatic"]
        titles += [s.title for s in choices]
        ids = [None] + [s.id for s in choices]
        row = Adw.ComboRow(title="Sensor", model=Gtk.StringList.new(titles))
        row.set_selected(ids.index(chosen) if chosen in ids else 0)
        row.connect("notify::selected", self._on_sensor, name, ids)
        return row, ids

    def _display_group(self) -> Adw.PreferencesGroup:
        group = Adw.PreferencesGroup(title="Display")
        unit = self.unit_row = Adw.ComboRow(title="Temperature unit",
                            model=Gtk.StringList.new(["Celsius", "Fahrenheit"]))
        unit.set_selected(int(self.config.fahrenheit))
        unit.connect("notify::selected", self._on_unit)
        group.add(unit)

        interval = self.interval_row = Adw.SpinRow.new_with_range(0.25, 5, 0.25)
        interval.set_title("Refresh every (seconds)")
        interval.set_digits(2)
        interval.set_value(self.config.interval_ms / 1000)
        interval.connect("notify::value", self._on_interval)
        group.add(interval)
        return group

    def _alert_group(self) -> Adw.PreferencesGroup:
        group = Adw.PreferencesGroup(title="Temperature alert")
        enabled = self.alert_row = Adw.SwitchRow(
            title="Flash when the CPU is hot",
            subtitle="Holds the CPU temperature on screen until it cools",
            active=self.config.alert_enabled)
        enabled.connect("notify::active", self._on_alert_enabled)
        group.add(enabled)

        threshold = self.threshold_row = Adw.SpinRow.new_with_range(30, 110, 1)
        threshold.set_title("Alert at (°C)")
        threshold.set_value(self.config.alert_celsius)
        threshold.connect("notify::value", self._on_alert_celsius)
        group.add(threshold)
        return group

    def _tray_group(self) -> Adw.PreferencesGroup:
        group = Adw.PreferencesGroup(title="Top bar")
        self.tray_row = Adw.SwitchRow(
            title="Show icon in the top bar",
            subtitle="Its menu changes the common settings",
            active=self.config.tray_icon)
        self.tray_row.connect("notify::active", self._on_tray_icon)
        group.add(self.tray_row)

        self.label_row = Adw.SwitchRow(
            title="Show CPU temperature next to the icon",
            active=self.config.tray_label)
        self.label_row.connect("notify::active", self._on_tray_label)
        group.add(self.label_row)
        return group

    def _service_group(self) -> Adw.PreferencesGroup:
        group = Adw.PreferencesGroup(title="Background service")
        self.service_row = Adw.SwitchRow(
            title="Drive the display",
            subtitle="Keeps running with this window closed and starts at login")
        self.service_installed = system.service_installed()
        if not self.service_installed:
            self.service_row.set_sensitive(False)
            self.service_row.set_subtitle("Not installed — run install.sh first")
        else:
            self.service_row.set_active(system.service_active())
        self._service_handler = self.service_row.connect(
            "notify::active", self._on_service)
        group.add(self.service_row)
        return group

    # Changes

    def _save(self, change) -> None:
        if self._syncing:
            return
        try:
            self.config = configuration.update(change)
        except OSError as error:
            self.toasts.add_toast(Adw.Toast(title=f"Could not save: {error.strerror}"))

    def _on_enabled(self, switch, _param, name) -> None:
        self._save(lambda c: setattr(c.screens[name], "enabled", switch.get_active()))

    def _on_seconds(self, row, _param, name) -> None:
        self._save(lambda c: setattr(c.screens[name], "seconds", int(row.get_value())))

    def _on_sensor(self, row, _param, name, ids) -> None:
        self._save(lambda c: setattr(c.screens[name], "sensor", ids[row.get_selected()]))

    def _on_unit(self, row, _param) -> None:
        self._save(lambda c: setattr(c, "fahrenheit", row.get_selected() == 1))

    def _on_interval(self, row, _param) -> None:
        self._save(lambda c: setattr(c, "interval_ms", round(row.get_value() * 1000)))

    def _on_alert_enabled(self, row, _param) -> None:
        self._save(lambda c: setattr(c, "alert_enabled", row.get_active()))

    def _on_alert_celsius(self, row, _param) -> None:
        self._save(lambda c: setattr(c, "alert_celsius", int(row.get_value())))

    def _on_tray_icon(self, row, _param) -> None:
        self._save(lambda c: setattr(c, "tray_icon", row.get_active()))
        if row.get_active() and not self._syncing:
            system.launch("tray")  # it quits by itself when switched off

    def _on_tray_label(self, row, _param) -> None:
        self._save(lambda c: setattr(c, "tray_label", row.get_active()))

    def _on_service(self, row, _param) -> None:
        if self._syncing:
            return
        wanted = row.get_active()
        error = system.set_service(wanted)
        if error:
            self.toasts.add_toast(Adw.Toast(title=error))
            with row.handler_block(self._service_handler):
                row.set_active(not wanted)

    def _sync(self) -> None:
        """Pick up changes made outside this window, such as from the top bar."""
        stamp = configuration.stamp()
        # Asking systemd is slower than reading a file, so do it less often.
        self._ticks += 1
        check_service = self.service_installed and self._ticks % 4 == 0
        if stamp == self._stamp and not check_service:
            return
        self._syncing = True
        try:
            if stamp != self._stamp:
                self._stamp = stamp
                self.config = configuration.load()
                for name, (switch, seconds, sensor_row, ids) in self.screen_widgets.items():
                    screen = self.config.screens[name]
                    switch.set_active(screen.enabled)
                    seconds.set_value(screen.seconds)
                    sensor_row.set_selected(
                        ids.index(screen.sensor) if screen.sensor in ids else 0)
                self.unit_row.set_selected(int(self.config.fahrenheit))
                self.interval_row.set_value(self.config.interval_ms / 1000)
                self.alert_row.set_active(self.config.alert_enabled)
                self.threshold_row.set_value(self.config.alert_celsius)
                if self.has_tray:
                    self.tray_row.set_active(self.config.tray_icon)
                    self.label_row.set_active(self.config.tray_label)
            if check_service:
                self.service_row.set_active(system.service_active())
        finally:
            self._syncing = False

    # Live values

    def _refresh(self) -> bool:
        self._sync()
        status = service.read_status()
        if status is None:
            self.preview.set_frame(None)
            self.status.set_label("Nothing is being sent to the display")
        elif status["error"]:
            self.preview.set_frame(None)
            self.status.set_label(status["error"])
        else:
            self.preview.set_frame(status["frame"])
            showing = configuration.SOURCE_TITLES.get(status["source"])
            self.status.set_label(
                f"{status['device']} · "
                + (f"showing {showing}" if showing else "no screen is on"))

        for name, row in self.screen_rows.items():
            sensor = sensors.resolve(name, self.sensors,
                                     self.config.screens[name].sensor)
            row.set_subtitle(_reading_text(sensor, self.config.fahrenheit))
        return True


class App(Adw.Application):
    def __init__(self) -> None:
        super().__init__(application_id=APP_ID)

    def do_activate(self) -> None:
        # Opening the app brings the icon back if it was quit from its menu.
        if configuration.load().tray_icon and system.tray_available():
            system.launch("tray")
        (self.get_active_window() or Window(self)).present()


def run() -> int:
    GLib.set_prgname(APP_ID)
    return App().run([])
