"""Settings window. It edits the config file; the service does the display work."""

import threading
from datetime import datetime

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
gi.require_version("Gdk", "4.0")
from gi.repository import Adw, Gdk, GLib, Gtk  # noqa: E402

from . import APP_ID, config as configuration, extras, sensors, service, system  # noqa: E402
from . import weather  # noqa: E402
from .preview import Preview  # noqa: E402


def _reading_text(sensor: sensors.Sensor | None, fahrenheit: bool) -> str:
    value = sensor.read() if sensor else None
    if value is None:
        return "No sensor found — this screen is skipped"
    if sensor.kind == "fan":
        return f"Now {value:.0f} RPM"
    return f"Now {sensors.format_temperature(value, fahrenheit)}"


def _extra_text(name: str, config: configuration.Config, status: dict | None) -> str:
    """The line under each screen that does not use a hardware sensor."""
    now = datetime.now()
    if name == "clock":
        hours, minutes = divmod(extras.clock(now, config.clock_24h), 100)
        return f"Now {hours}:{minutes:02d}"
    if name == "date":
        return f"Today shows as {extras.date(now, config.date_month_first):04d}"
    if name == "ram":
        value = extras.ram(config.ram_mode)
        if value is None:
            return "Not available"
        if config.ram_mode == "percent":
            return f"Now {value:.0f}% used"
        return f"Now {value:.1f} GB {'used' if config.ram_mode == 'used_gb' else 'free'}"

    if config.weather_latitude is None or config.weather_longitude is None:
        return "Open this row and set a location"
    place = config.weather_place or "Chosen location"
    reading = (status or {}).get("weather") or {}
    celsius = reading.get("celsius")
    if not config.screens["weather"].enabled or status is None:
        return place
    if celsius is not None:
        text = f"{place} · Now {sensors.format_temperature(celsius, config.fahrenheit)}"
        if config.fahrenheit:
            celsius = celsius * 9 / 5 + 32
        if round(celsius, 1) < 0:
            text += " · skipped, the display has no minus sign"
        return text
    return f"{place} · {reading.get('error') or 'Fetching…'}"


def _window_height() -> int:
    """Less on a short screen, as the window cannot be resized to fit it."""
    monitors = Gdk.Display.get_default().get_monitors()
    return min([860, *(m.get_geometry().height - 100 for m in monitors)])


class Window(Adw.ApplicationWindow):
    def __init__(self, app: Adw.Application) -> None:
        # Not resizable, which also stops it being maximized.
        super().__init__(application=app, title="Gamdias Display",
                         default_width=520, default_height=_window_height(),
                         resizable=False)
        self.config = configuration.load()
        self._stamp = configuration.stamp()
        self._syncing = False  # true while widgets are being set from the file
        self._ticks = 0
        self.sensors = sensors.scan()
        self._searches = 0  # to ignore the reply to an outdated search
        self._places: list[weather.Place] = []
        self.screen_rows: dict[str, Adw.ExpanderRow] = {}
        self.screen_widgets: dict[str, tuple] = {}

        page = Adw.PreferencesPage()
        page.add(self._preview_group())
        page.add(self._screens_group(
            "Screens", "The display rotates through the screens that are on.",
            configuration.HARDWARE_SOURCES))
        more = self._screens_group(
            "More screens", None,
            [n for n in configuration.SOURCES if n not in configuration.HARDWARE_SOURCES])
        page.add(more)
        page.add(self._display_group())
        page.add(self._alert_group())
        if system.tray_available():
            page.add(self._tray_group())
        page.add(self._service_group())
        page.add(self._reset_group())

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

    def _screens_group(self, title, description, names) -> Adw.PreferencesGroup:
        group = Adw.PreferencesGroup(title=title)
        if description:
            group.set_description(description)
        for name in names:
            screen = self.config.screens[name]
            row = Adw.ExpanderRow(title=configuration.SOURCE_TITLES[name],
                                  use_markup=False)
            switch = Gtk.Switch(active=screen.enabled, valign=Gtk.Align.CENTER)
            switch.connect("notify::active", self._on_enabled, name)
            row.add_suffix(switch)

            seconds = Adw.SpinRow.new_with_range(1, 3600, 1)
            seconds.set_title("Seconds on screen")
            seconds.set_value(screen.seconds)
            seconds.connect("notify::value", self._on_seconds, name)
            row.add_row(seconds)

            sensor_row, ids = None, []
            if name in configuration.HARDWARE_SOURCES:
                sensor_row, ids = self._sensor_row(name, screen.sensor)
                row.add_row(sensor_row)
            else:
                for option in self._options(name):
                    row.add_row(option)
            self.screen_widgets[name] = (switch, seconds, sensor_row, ids)
            group.add(row)
            self.screen_rows[name] = row
        return group

    def _options(self, name: str) -> list[Gtk.Widget]:
        """The settings specific to one of the extra screens."""
        if name == "clock":
            row = self.clock_row = Adw.SwitchRow(
                title="24-hour clock", active=self.config.clock_24h)
            row.connect("notify::active", self._on_clock)
            return [row]
        if name == "date":
            row = self.date_row = Adw.ComboRow(
                title="Order",
                model=Gtk.StringList.new(["Day, month", "Month, day"]))
            row.set_selected(int(self.config.date_month_first))
            row.connect("notify::selected", self._on_date)
            return [row]
        if name == "ram":
            row = self.ram_row = Adw.ComboRow(
                title="Show",
                model=Gtk.StringList.new(["Percent used", "GB used", "GB free"]))
            row.set_selected(configuration.RAM_MODES.index(self.config.ram_mode))
            row.connect("notify::selected", self._on_ram)
            return [row]

        location = self.location_row = Adw.EntryRow(
            title="City, or latitude, longitude", show_apply_button=True,
            text=self.config.weather_place)
        location.connect("apply", self._on_location)
        matches = self.matches_row = Adw.ComboRow(title="Matches", visible=False)
        self._matches_handler = matches.connect("notify::selected", self._on_match)
        minutes = self.minutes_row = Adw.SpinRow.new_with_range(10, 120, 5)
        minutes.set_title("Update every (minutes)")
        minutes.set_value(self.config.weather_minutes)
        minutes.connect("notify::value", self._on_minutes)
        credit = Adw.ActionRow(
            title="Weather data by Open-Meteo.com",
            subtitle="Your location is sent there while this screen is on")
        return [location, matches, minutes, credit]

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
        interval.set_title("Update readings every (seconds)")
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
        self.login_row = Adw.SwitchRow(
            title="Start at login",
            subtitle="Drives the display, and shows the top bar icon, "
                     "when you log in")
        self.service_row = Adw.SwitchRow(
            title="Drive the display",
            subtitle="Keeps running with this window closed")
        self.service_installed = system.service_installed()
        if not self.service_installed:
            for row in (self.login_row, self.service_row):
                row.set_sensitive(False)
                row.set_subtitle("Not installed — run install.sh first")
        else:
            self.login_row.set_active(system.login_enabled())
            self.service_row.set_active(system.service_active())
        self._login_handler = self.login_row.connect(
            "notify::active", self._on_login)
        self._service_handler = self.service_row.connect(
            "notify::active", self._on_service)
        group.add(self.login_row)
        group.add(self.service_row)
        return group

    def _reset_group(self) -> Adw.PreferencesGroup:
        group = Adw.PreferencesGroup()
        row = Adw.ActionRow(title="Reset settings",
                            subtitle="Go back to the defaults")
        button = Gtk.Button(label="Reset…", valign=Gtk.Align.CENTER)
        button.add_css_class("destructive-action")
        button.connect("clicked", self._on_reset)
        row.add_suffix(button)
        group.add(row)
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

    def _on_clock(self, row, _param) -> None:
        self._save(lambda c: setattr(c, "clock_24h", row.get_active()))

    def _on_date(self, row, _param) -> None:
        self._save(lambda c: setattr(c, "date_month_first", row.get_selected() == 1))

    def _on_ram(self, row, _param) -> None:
        self._save(lambda c: setattr(
            c, "ram_mode", configuration.RAM_MODES[row.get_selected()]))

    def _on_minutes(self, row, _param) -> None:
        self._save(lambda c: setattr(c, "weather_minutes", int(row.get_value())))

    def _on_location(self, row) -> None:
        query = row.get_text().strip()
        self._searches += 1
        number = self._searches
        self.matches_row.set_visible(False)
        if not query:
            self._set_place(None)
            return

        def find() -> None:
            try:
                places, error = weather.search(query), None
            except weather.WeatherError as failure:
                places, error = [], str(failure)
            GLib.idle_add(self._on_places, number, places, error)

        threading.Thread(target=find, daemon=True).start()

    def _on_places(self, number: int, places: list, error: str | None) -> bool:
        if number != self._searches:
            return False
        if not places:
            self.toasts.add_toast(Adw.Toast(title=error or "No place found"))
            return False
        self._places = places
        with self.matches_row.handler_block(self._matches_handler):
            self.matches_row.set_model(Gtk.StringList.new([p.name for p in places]))
            self.matches_row.set_selected(0)
        self.matches_row.set_visible(len(places) > 1)
        self._set_place(places[0])
        return False

    def _on_match(self, row, _param) -> None:
        if 0 <= row.get_selected() < len(self._places):
            self._set_place(self._places[row.get_selected()])

    def _set_place(self, place: weather.Place | None) -> None:
        def change(config: configuration.Config) -> None:
            config.weather_place = place.name if place else ""
            config.weather_latitude = place.latitude if place else None
            config.weather_longitude = place.longitude if place else None

        self._save(change)
        self.location_row.set_text(self.config.weather_place)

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
        self._switch_system(row, self._service_handler, system.set_service)

    def _on_login(self, row, _param) -> None:
        self._switch_system(row, self._login_handler, system.set_login)

    def _switch_system(self, row, handler: int, change) -> None:
        if self._syncing:
            return
        wanted = row.get_active()
        error = change(wanted)
        if error:
            self.toasts.add_toast(Adw.Toast(title=error))
            with row.handler_block(handler):
                row.set_active(not wanted)

    def _on_reset(self, _button) -> None:
        dialog = Adw.AlertDialog(
            heading="Reset all settings?",
            body="Screens, sensors, units, the alert, the top bar and your "
                 "weather location go back to the defaults. Start at login "
                 "and Drive the display stay as they are.")
        dialog.add_response("cancel", "Cancel")
        dialog.add_response("reset", "Reset")
        dialog.set_response_appearance("reset", Adw.ResponseAppearance.DESTRUCTIVE)
        dialog.set_close_response("cancel")
        dialog.connect("response", self._on_reset_response)
        dialog.present(self)

    def _on_reset_response(self, _dialog, response: str) -> None:
        if response != "reset":
            return
        try:
            self.config = configuration.reset()
        except OSError as error:
            self.toasts.add_toast(Adw.Toast(title=f"Could not save: {error.strerror}"))
            return
        # The location search is not part of the usual sync.
        self._searches += 1
        self.location_row.set_text("")
        self.matches_row.set_visible(False)
        self._refresh()
        if self.has_tray:
            system.launch("tray")  # in case it had been switched off
        self.toasts.add_toast(Adw.Toast(title="Settings reset"))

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
                    if sensor_row:
                        sensor_row.set_selected(
                            ids.index(screen.sensor) if screen.sensor in ids else 0)
                self.clock_row.set_active(self.config.clock_24h)
                self.date_row.set_selected(int(self.config.date_month_first))
                self.ram_row.set_selected(configuration.RAM_MODES.index(self.config.ram_mode))
                self.minutes_row.set_value(self.config.weather_minutes)
                self.unit_row.set_selected(int(self.config.fahrenheit))
                self.interval_row.set_value(self.config.interval_ms / 1000)
                self.alert_row.set_active(self.config.alert_enabled)
                self.threshold_row.set_value(self.config.alert_celsius)
                if self.has_tray:
                    self.tray_row.set_active(self.config.tray_icon)
                    self.label_row.set_active(self.config.tray_label)
            if check_service:
                self.login_row.set_active(system.login_enabled())
                self.service_row.set_active(system.service_active())
        finally:
            self._syncing = False

    # Live values

    def _refresh(self) -> bool:
        self._sync()
        status = service.read_status()
        ok = status is not None and not status["error"]
        self.preview.set_frame(status["frame"] if ok else None)
        if status is None:
            self.status.set_label("Nothing is being sent to the display")
        elif status["error"]:
            self.status.set_label(status["error"])
        else:
            showing = configuration.SOURCE_TITLES.get(status["source"])
            self.status.set_label(
                f"{status['device']} · "
                + (f"showing {showing}" if showing else "no screen is on"))

        for name, row in self.screen_rows.items():
            if name in configuration.HARDWARE_SOURCES:
                sensor = sensors.resolve(name, self.sensors,
                                         self.config.screens[name].sensor)
                text = _reading_text(sensor, self.config.fahrenheit)
            else:
                text = _extra_text(name, self.config, status)
            row.set_subtitle(text)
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
