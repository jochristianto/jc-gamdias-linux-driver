"""Top bar icon with a menu for the common settings.

This is its own process because the indicator library needs GTK 3, while the
settings window uses GTK 4.
"""

from pathlib import Path

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("AyatanaAppIndicator3", "0.1")
from gi.repository import AyatanaAppIndicator3 as AppIndicator, GLib, Gtk  # noqa: E402

from . import APP_ID, config as configuration, sensors, system  # noqa: E402

TRAY_ID = f"{APP_ID}.Tray"
ICON = f"{APP_ID}-symbolic"
REFRESH_SECONDS = 2


class Tray(Gtk.Application):
    def __init__(self) -> None:
        super().__init__(application_id=TRAY_ID)  # allows only one icon
        self._syncing = False
        self._ticks = 0
        self._sensors: list[sensors.Sensor] = []

    def do_startup(self) -> None:
        Gtk.Application.do_startup(self)
        self.hold()  # there is no window to keep the process alive
        self.indicator = AppIndicator.Indicator.new(
            TRAY_ID, ICON, AppIndicator.IndicatorCategory.HARDWARE)
        self.indicator.set_title("Gamdias Display")
        source_icons = Path(__file__).resolve().parents[1] / "data"
        if source_icons.is_dir():  # running from the source folder
            self.indicator.set_icon_theme_path(str(source_icons))
        self.indicator.set_menu(self._build_menu())
        self.indicator.set_status(AppIndicator.IndicatorStatus.ACTIVE)
        self._sensors = sensors.scan()
        self.service_installed = system.service_installed()
        self.service_item.set_sensitive(self.service_installed)
        self.login_item.set_sensitive(self.service_installed)
        self._refresh()
        GLib.timeout_add_seconds(REFRESH_SECONDS, self._refresh)

    def do_activate(self) -> None:
        pass

    def _build_menu(self) -> Gtk.Menu:
        menu = Gtk.Menu()

        def add(item: Gtk.MenuItem) -> Gtk.MenuItem:
            menu.append(item)
            return item

        def separator() -> None:
            add(Gtk.SeparatorMenuItem())

        def check(label: str, handler, *args) -> Gtk.CheckMenuItem:
            item = add(Gtk.CheckMenuItem(label=label))
            item.connect("toggled", handler, *args)
            return item

        self.reading_item = add(Gtk.MenuItem(label="Gamdias Display", sensitive=False))
        separator()
        add(Gtk.MenuItem(label="Screens on the display", sensitive=False))
        self.screen_items = {
            name: check(title, self._on_screen, name)
            for name, title in configuration.SOURCE_TITLES.items()
        }
        separator()
        self.celsius_item = add(Gtk.RadioMenuItem.new_with_label(None, "Celsius"))
        self.fahrenheit_item = add(Gtk.RadioMenuItem.new_with_label_from_widget(
            self.celsius_item, "Fahrenheit"))
        self.fahrenheit_item.connect("toggled", self._on_unit)
        separator()
        self.alert_item = check("Flash when the CPU is hot", self._on_alert)
        self.label_item = check("Show temperature here", self._on_label)
        self.service_item = check("Drive the display", self._on_service)
        self.login_item = check("Start at login", self._on_login)
        separator()
        add(Gtk.MenuItem(label="Settings…")).connect(
            "activate", lambda _item: system.launch("gui"))
        add(Gtk.MenuItem(label="Quit")).connect(
            "activate", lambda _item: self.quit())
        menu.show_all()
        return menu

    # Changes

    def _save(self, change) -> None:
        if self._syncing:
            return
        try:
            configuration.update(change)
        except OSError as error:
            print(f"Could not save settings: {error.strerror}")
        self._show(configuration.load())

    def _on_screen(self, item, name) -> None:
        self._save(lambda c: setattr(c.screens[name], "enabled", item.get_active()))

    def _on_unit(self, item) -> None:
        self._save(lambda c: setattr(c, "fahrenheit", item.get_active()))

    def _on_alert(self, item) -> None:
        self._save(lambda c: setattr(c, "alert_enabled", item.get_active()))

    def _on_label(self, item) -> None:
        self._save(lambda c: setattr(c, "tray_label", item.get_active()))

    def _on_service(self, item) -> None:
        self._switch_system(item, system.set_service)

    def _on_login(self, item) -> None:
        self._switch_system(item, system.set_login)

    def _switch_system(self, item, change) -> None:
        if self._syncing:
            return
        error = change(item.get_active())
        if error:
            print(error)
        self._ticks = 0
        self._sync_service()

    # Display

    def _sync_service(self) -> None:
        self._syncing = True
        self.service_item.set_active(system.service_active())
        self.login_item.set_active(system.login_enabled())
        self._syncing = False

    def _show(self, config: configuration.Config) -> None:
        """Make the menu and the top bar label match the settings and sensors."""
        self._syncing = True
        for name, item in self.screen_items.items():
            item.set_active(config.screens[name].enabled)
        (self.fahrenheit_item if config.fahrenheit
         else self.celsius_item).set_active(True)
        self.alert_item.set_active(config.alert_enabled)
        self.label_item.set_active(config.tray_label)
        self._syncing = False

        values = {}
        for name in ("cpu_temp", "fan_speed"):
            sensor = sensors.resolve(name, self._sensors, config.screens[name].sensor)
            values[name] = sensor.read() if sensor else None
        cpu, fan = values["cpu_temp"], values["fan_speed"]

        readings = []
        if cpu is not None:
            readings.append(f"CPU {sensors.format_temperature(cpu, config.fahrenheit)}")
        if fan is not None:
            readings.append(f"Fan {fan:.0f} RPM")
        self.reading_item.set_label(" · ".join(readings) or "No sensor found")

        label = ""
        if config.tray_label and cpu is not None:
            label = sensors.format_temperature(cpu, config.fahrenheit, decimals=0)
        self.indicator.set_label(label, "188 °F" if label else "")

    def _refresh(self) -> bool:
        config = configuration.load()
        if not config.tray_icon:  # switched off in the settings window
            self.quit()
            return False
        self._ticks += 1
        if self.service_installed and self._ticks % 5 == 1:
            self._sync_service()
            # A fan driver may have been loaded since the last scan.
            if not sensors.resolve("fan_speed", self._sensors):
                self._sensors = sensors.scan()
        self._show(config)
        return True


def run() -> int:
    if not configuration.load().tray_icon:
        return 0
    GLib.set_prgname(TRAY_ID)
    return Tray().run([])
