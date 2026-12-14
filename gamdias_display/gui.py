"""Settings window. It edits the config file; the service does the display work."""

import subprocess

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, GLib, Gtk  # noqa: E402

from . import APP_ID, SERVICE_NAME, config as configuration, sensors, service  # noqa: E402
from .preview import Preview  # noqa: E402


def _systemctl(*args: str) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(["systemctl", "--user", *args],
                              capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.TimeoutExpired) as error:
        return subprocess.CompletedProcess(args, 1, "", str(error))


def _reading_text(sensor: sensors.Sensor | None, fahrenheit: bool) -> str:
    value = sensor.read() if sensor else None
    if value is None:
        return "No sensor found — this screen is skipped"
    if sensor.kind == "fan":
        return f"Now {value:.0f} RPM"
    if fahrenheit:
        return f"Now {value * 9 / 5 + 32:.1f} °F"
    return f"Now {value:.1f} °C"


class Window(Adw.ApplicationWindow):
    def __init__(self, app: Adw.Application) -> None:
        super().__init__(application=app, title="Gamdias Display",
                         default_width=520, default_height=860)
        self.config = configuration.load()
        self.sensors = sensors.scan()
        self.screen_rows: dict[str, Adw.ExpanderRow] = {}

        page = Adw.PreferencesPage()
        page.add(self._preview_group())
        page.add(self._screens_group())
        page.add(self._display_group())
        page.add(self._alert_group())
        page.add(self._service_group())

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

            row.add_row(self._sensor_row(name, screen.sensor))
            group.add(row)
            self.screen_rows[name] = row
        return group

    def _sensor_row(self, name: str, chosen: str | None) -> Adw.ComboRow:
        choices = [s for s in self.sensors
                   if s.kind == sensors.KIND_FOR_SOURCE[name]]
        auto = sensors.resolve(name, self.sensors)
        titles = [f"Automatic ({auto.title})" if auto else "Automatic"]
        titles += [s.title for s in choices]
        ids = [None] + [s.id for s in choices]
        row = Adw.ComboRow(title="Sensor", model=Gtk.StringList.new(titles))
        row.set_selected(ids.index(chosen) if chosen in ids else 0)
        row.connect("notify::selected", self._on_sensor, name, ids)
        return row

    def _display_group(self) -> Adw.PreferencesGroup:
        group = Adw.PreferencesGroup(title="Display")
        unit = Adw.ComboRow(title="Temperature unit",
                            model=Gtk.StringList.new(["Celsius", "Fahrenheit"]))
        unit.set_selected(int(self.config.fahrenheit))
        unit.connect("notify::selected", self._on_unit)
        group.add(unit)

        interval = Adw.SpinRow.new_with_range(0.25, 5, 0.25)
        interval.set_title("Refresh every (seconds)")
        interval.set_digits(2)
        interval.set_value(self.config.interval_ms / 1000)
        interval.connect("notify::value", self._on_interval)
        group.add(interval)
        return group

    def _alert_group(self) -> Adw.PreferencesGroup:
        group = Adw.PreferencesGroup(title="Temperature alert")
        enabled = Adw.SwitchRow(
            title="Flash when the CPU is hot",
            subtitle="Holds the CPU temperature on screen until it cools",
            active=self.config.alert_enabled)
        enabled.connect("notify::active", self._on_alert_enabled)
        group.add(enabled)

        threshold = Adw.SpinRow.new_with_range(30, 110, 1)
        threshold.set_title("Alert at (°C)")
        threshold.set_value(self.config.alert_celsius)
        threshold.connect("notify::value", self._on_alert_celsius)
        group.add(threshold)
        return group

    def _service_group(self) -> Adw.PreferencesGroup:
        group = Adw.PreferencesGroup(title="Background service")
        self.service_row = Adw.SwitchRow(
            title="Drive the display",
            subtitle="Keeps running with this window closed and starts at login")
        if _systemctl("cat", SERVICE_NAME).returncode != 0:
            self.service_row.set_sensitive(False)
            self.service_row.set_subtitle("Not installed — run install.sh first")
        else:
            self.service_row.set_active(
                _systemctl("is-active", SERVICE_NAME).returncode == 0)
        self._service_handler = self.service_row.connect(
            "notify::active", self._on_service)
        group.add(self.service_row)
        return group

    # Changes

    def _save(self) -> None:
        try:
            configuration.save(self.config)
        except OSError as error:
            self.toasts.add_toast(Adw.Toast(title=f"Could not save: {error.strerror}"))

    def _on_enabled(self, switch, _param, name) -> None:
        self.config.screens[name].enabled = switch.get_active()
        self._save()

    def _on_seconds(self, row, _param, name) -> None:
        self.config.screens[name].seconds = int(row.get_value())
        self._save()

    def _on_sensor(self, row, _param, name, ids) -> None:
        self.config.screens[name].sensor = ids[row.get_selected()]
        self._save()

    def _on_unit(self, row, _param) -> None:
        self.config.fahrenheit = row.get_selected() == 1
        self._save()

    def _on_interval(self, row, _param) -> None:
        self.config.interval_ms = round(row.get_value() * 1000)
        self._save()

    def _on_alert_enabled(self, row, _param) -> None:
        self.config.alert_enabled = row.get_active()
        self._save()

    def _on_alert_celsius(self, row, _param) -> None:
        self.config.alert_celsius = int(row.get_value())
        self._save()

    def _on_service(self, row, _param) -> None:
        wanted = row.get_active()
        result = _systemctl("enable" if wanted else "disable", "--now", SERVICE_NAME)
        if result.returncode != 0:
            message = result.stderr.strip().splitlines()
            self.toasts.add_toast(Adw.Toast(
                title=message[-1] if message else "systemctl failed"))
            with row.handler_block(self._service_handler):
                row.set_active(not wanted)

    # Live values

    def _refresh(self) -> bool:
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
        (self.get_active_window() or Window(self)).present()


def run() -> int:
    GLib.set_prgname(APP_ID)
    return App().run([])
