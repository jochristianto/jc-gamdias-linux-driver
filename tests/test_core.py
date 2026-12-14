import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

from gamdias_display import config, device, extras, protocol, sensors, service, weather

B = protocol.BLANK


class ProtocolTest(unittest.TestCase):
    def test_init_packet(self):
        packet = protocol.init_packet()
        self.assertEqual(len(packet), 64)
        self.assertEqual(packet[:3], bytes([0x3A, 0xB5, 0x20]))
        self.assertEqual(packet[12], (0x3A + 0xB5 + 0x20) & 0xFF)
        self.assertFalse(any(packet[13:]))

    def test_celsius_packet(self):
        packet = protocol.display_packet(protocol.temperature_frame(45.7))
        head = [0x3A, 0xB5, 0x01, B, 4, 5, 7, 1, 1, 1, 0, 0]
        self.assertEqual(list(packet[:12]), head)
        self.assertEqual(packet[12], sum(head) & 0xFF)

    def test_fahrenheit(self):
        frame = protocol.temperature_frame(42.5, fahrenheit=True)
        self.assertEqual((frame.digits, frame.celsius), ((1, 0, 8, 5), False))

    def test_leading_zeros(self):
        self.assertEqual(protocol.temperature_frame(5).digits, (B, B, 5, 0))
        self.assertEqual(protocol.temperature_frame(0).digits, (B, B, 0, 0))
        self.assertEqual(protocol.fan_frame(900).digits, (B, 9, 0, 0))
        self.assertEqual(protocol.fan_frame(0).digits, (B, B, B, 0))

    def test_clamped(self):
        self.assertEqual(protocol.fan_frame(12000).digits, (9, 9, 9, 9))
        self.assertEqual(protocol.temperature_frame(-5).digits, (B, B, 0, 0))


class DeviceTest(unittest.TestCase):
    def test_find(self):
        with tempfile.TemporaryDirectory() as root:
            for name, hid_id in (("hidraw0", "0003:0000046D:0000C548"),
                                 ("hidraw3", "0003:00001B80:0000B53A")):
                folder = Path(root, name, "device")
                folder.mkdir(parents=True)
                (folder / "uevent").write_text(f"DRIVER=hid-generic\nHID_ID={hid_id}\n")
            self.assertEqual(device.find(Path(root)),
                             (Path("/dev/hidraw3"), "BOREAS P2-62D"))

    def test_write_prefixes_report_number(self):
        with mock.patch.object(device, "find", return_value=(Path("/dev/x"), "test")), \
             mock.patch.object(device.os, "open", return_value=99), \
             mock.patch.object(device.os, "write") as write, \
             mock.patch.object(device.os, "close"):
            display = device.Display()
            display.open()
            write.assert_called_once_with(99, b"\x00" + protocol.init_packet())
            write.side_effect = OSError(19, "No such device")
            with self.assertRaises(device.DeviceError):
                display.show(protocol.fan_frame(1))
            self.assertFalse(display.is_open)


def fake_hwmon(root: Path, index: int, chip: str, files: dict[str, str]) -> None:
    folder = root / f"hwmon{index}"
    folder.mkdir()
    for name, text in {"name": chip, **files}.items():
        (folder / name).write_text(text + "\n")


class SensorTest(unittest.TestCase):
    def test_detection(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            fake_hwmon(root, 0, "acpitz", {"temp1_input": "27800"})
            fake_hwmon(root, 2, "coretemp", {
                "temp2_input": "36000", "temp2_label": "Core 0",
                "temp1_input": "41000", "temp1_label": "Package id 0"})
            fake_hwmon(root, 10, "nct6687", {
                "fan1_input": "1200", "fan2_input": "800"})
            fake_hwmon(root, 1, "acpi_fan", {"fan1_input": ""})
            found = sensors.scan(root)
            self.assertEqual(sensors.resolve("cpu_temp", found).read(), 41.0)
            self.assertEqual(sensors.resolve("fan_speed", found).read(), 1200)
            self.assertIsNone(sensors.resolve("gpu_temp", found))
            chosen = "nct6687/virtual/fan2"
            self.assertEqual(sensors.resolve("fan_speed", found, chosen).read(), 800)


class ConfigTest(unittest.TestCase):
    def test_round_trip(self):
        with tempfile.TemporaryDirectory() as folder:
            file = Path(folder, "nested", "config.json")
            original = config.Config(fahrenheit=True)
            original.screens["gpu_temp"].enabled = True
            config.save(original, file)
            self.assertEqual(config.load(file), original)

    def test_bad_input_falls_back(self):
        self.assertEqual(config.from_dict([1]), config.Config())
        loaded = config.from_dict({"interval_ms": 1, "fahrenheit": "yes",
                                   "screens": {"cpu_temp": {"seconds": "x"}}})
        self.assertEqual(loaded.interval_ms, 250)
        self.assertFalse(loaded.fahrenheit)
        self.assertEqual(loaded.screens["cpu_temp"].seconds, 10)


    def test_update_keeps_other_changes(self):
        with tempfile.TemporaryDirectory() as folder:
            file = Path(folder, "config.json")
            config.update(lambda c: setattr(c, "fahrenheit", True), file)
            saved = config.update(lambda c: setattr(c, "tray_icon", False), file)
            self.assertEqual((saved.fahrenheit, saved.tray_icon), (True, False))
            self.assertEqual(config.load(file), saved)


class FormatTest(unittest.TestCase):
    def test_temperature(self):
        self.assertEqual(sensors.format_temperature(42.5, False), "42.5 °C")
        self.assertEqual(sensors.format_temperature(42.5, True, decimals=0), "108 °F")


class ExtrasTest(unittest.TestCase):
    def test_clock_and_date(self):
        now = datetime(2026, 3, 5, 0, 7)
        self.assertEqual(extras.clock(now, True), 7)
        self.assertEqual(extras.clock(now, False), 1207)
        self.assertEqual(extras.clock(now.replace(hour=21), False), 907)
        self.assertEqual(extras.date(now, month_first=False), 503)
        self.assertEqual(extras.date(now, month_first=True), 305)

    def test_leading_zeros(self):
        self.assertEqual(protocol.number_frame(7, min_digits=4).digits, (0, 0, 0, 7))
        self.assertEqual(protocol.number_frame(907, min_digits=3).digits, (B, 9, 0, 7))
        self.assertEqual(protocol.number_frame(5).digits, (B, B, B, 5))
        frame = protocol.number_frame(0.4, decimal=True)
        self.assertEqual((frame.digits, frame.decimal, frame.fan), ((B, B, 0, 4), True, False))

    def test_ram(self):
        with tempfile.TemporaryDirectory() as folder:
            file = Path(folder, "meminfo")
            file.write_text("MemTotal:  8388608 kB\nMemAvailable:  2097152 kB\n")
            self.assertEqual(extras.ram("percent", file), 75)
            self.assertEqual(extras.ram("used_gb", file), 6)
            self.assertEqual(extras.ram("free_gb", file), 2)
            self.assertIsNone(extras.ram("percent", Path(folder, "missing")))


class WeatherTest(unittest.TestCase):
    def test_search(self):
        reply = {"results": [
            {"name": "Paris", "admin1": "Texas", "country": "United States",
             "latitude": 33.66094, "longitude": -95.55551},
            {"name": "Paris", "admin1": "Ile-de-France", "country": "France",
             "latitude": 48.85341, "longitude": 2.3488}]}
        with mock.patch.object(weather, "_get", return_value=reply):
            self.assertEqual(len(weather.search("Paris")), 2)
            self.assertEqual(weather.search("Paris, France"), [weather.Place(
                "Paris, Ile-de-France, France", 48.85, 2.35)])

    def test_coordinates_need_no_request(self):
        with mock.patch.object(weather, "_get", side_effect=AssertionError):
            self.assertEqual(weather.search("51.5074, -0.1278")[0].latitude, 51.51)
        self.assertIsNone(weather.parse_coordinates("91, 0"))

    def test_caching_retry_and_staleness(self):
        now, replies, calls = [10_000.0], [], []

        def fetch(*location):
            calls.append(location)
            reply = replies.pop(0)
            if isinstance(reply, Exception):
                raise reply
            return reply

        watcher = weather.Weather(fetch, start=lambda job: job(), clock=lambda: now[0])
        replies[:] = [21.0, weather.WeatherError("offline"), 22.0]
        self.assertEqual(watcher.celsius(1.0, 2.0, 15), 21.0)
        watcher.celsius(1.0, 2.0, 15)
        self.assertEqual(len(calls), 1)
        now[0] += 15 * 60
        self.assertEqual(watcher.celsius(1.0, 2.0, 15), 21.0)  # keeps the last value
        self.assertEqual(watcher.error, "offline")
        now[0] += weather.RETRY_SECONDS
        self.assertEqual(watcher.celsius(1.0, 2.0, 15), 22.0)
        self.assertIsNone(watcher.error)
        now[0] += weather.STALE_SECONDS + 1
        replies[:] = [weather.WeatherError("offline")]
        self.assertIsNone(watcher.celsius(1.0, 2.0, 15))


class ResendTest(unittest.TestCase):
    def test_resends_between_readings(self):
        with tempfile.TemporaryDirectory() as folder, \
             mock.patch.dict("os.environ", {"XDG_CONFIG_HOME": folder}):
            config.save(config.Config(interval_ms=2000))
            running = service.Service()
            running.display = mock.Mock(is_open=True)
            running.display.name = "test"
            with mock.patch.object(running, "_read_sensors",
                                   return_value={"cpu_temp": 40.0}) as read:
                for half_seconds in range(5):  # 0 to 2 s
                    running.tick(half_seconds * device.RESEND_SECONDS)
            self.assertEqual(running.display.show.call_count, 5)
            self.assertEqual(read.call_count, 2)


class ScrollTimingTest(unittest.TestCase):
    def test_service_speeds_up_for_running_text(self):
        with tempfile.TemporaryDirectory() as folder, \
             mock.patch.dict("os.environ", {"XDG_CONFIG_HOME": folder}):
            settings = config.Config(running_text=True, scroll_ms=250)
            for name, screen in settings.screens.items():
                screen.enabled = name == "clock"
            config.save(settings)
            running = service.Service()
            running.display = mock.Mock(is_open=True)
            running.display.name = "test"
            with mock.patch.object(running, "_read_sensors", return_value={}):
                self.assertEqual(running.tick(0)["source"], "ticker")
            self.assertEqual(running.period, 0.25)


class ComposeTest(unittest.TestCase):
    def shown(self, settings, readings, rotation, now):
        result = service.compose(settings, readings, rotation, now)
        return result and result[0]

    def test_rotation_skips_missing_and_disabled(self):
        settings, rotation = config.Config(), service.Rotation()
        readings = {"cpu_temp": 40.0, "fan_speed": 1000.0, "gpu_temp": 50.0}
        self.assertEqual(self.shown(settings, readings, rotation, 0), "cpu_temp")
        self.assertEqual(self.shown(settings, readings, rotation, 9), "cpu_temp")
        self.assertEqual(self.shown(settings, readings, rotation, 10), "fan_speed")
        self.assertEqual(self.shown(settings, readings, rotation, 15), "cpu_temp")
        del readings["fan_speed"]
        self.assertEqual(self.shown(settings, readings, rotation, 100), "cpu_temp")
        self.assertIsNone(self.shown(settings, {}, rotation, 101))

    def test_extra_screens(self):
        settings = config.Config()
        for screen in settings.screens.values():
            screen.enabled = False
        settings.screens["weather"].enabled = True
        readings = {"weather": -5.0}
        self.assertIsNone(service.compose(settings, readings, service.Rotation(), 0))
        settings.fahrenheit = True  # -5 °C is 23 °F, which can be shown
        _source, frame = service.compose(settings, readings, service.Rotation(), 0)
        self.assertEqual((frame.digits, frame.cpu_icon), ((B, 2, 3, 0), False))

        settings.screens["weather"].enabled = False
        settings.screens["clock"].enabled = True
        settings.fahrenheit = False
        _source, frame = service.compose(settings, {"clock": 5}, service.Rotation(), 0)
        self.assertEqual((frame.digits, frame.fan, frame.celsius, frame.cpu_icon),
                         ((0, 0, 0, 5), False, True, False))
        settings.extras_fan_icon = True
        _source, frame = service.compose(settings, {"clock": 5}, service.Rotation(), 0)
        self.assertEqual((frame.fan, frame.celsius), (True, False))

    def test_scroll_windows(self):
        self.assertEqual(protocol.scroll_windows(["12", "3"]), [
            (B, B, B, 1), (B, B, 1, 2), (B, 1, 2, B), (1, 2, B, B),
            (2, B, B, 3), (B, B, 3, B), (B, 3, B, B), (3, B, B, B)])

    def test_running_text(self):
        settings = config.Config(running_text=True, scroll_ms=400)
        for name, screen in settings.screens.items():
            screen.enabled = name in ("cpu_temp", "clock", "ram")
        settings.screens["cpu_temp"].seconds = 2
        settings.ram_mode = "used_gb"
        readings = {"cpu_temp": 40.0, "clock": 1432, "ram": 12.6}
        rotation = service.Rotation()

        def at(now):
            source, frame = service.compose(settings, readings, rotation, now)
            return source, frame.digits, frame.decimal

        self.assertEqual(at(0), ("cpu_temp", (B, 4, 0, 0), True))
        steps = [at(2 + index * 0.4) for index in range(11)]
        self.assertEqual({source for source, _, _ in steps}, {"ticker"})
        self.assertEqual(
            [digits for _, digits, _ in steps],
            protocol.scroll_windows(["1432", "13"])[:11])
        self.assertFalse(any(decimal for _, _, decimal in steps))
        self.assertEqual(at(2 + 14 * 0.4)[0], "cpu_temp")  # after one full pass

    def test_alert_takes_over_and_flashes(self):
        settings = config.Config(alert_enabled=True, alert_celsius=80)
        settings.screens["cpu_temp"].enabled = False
        readings = {"cpu_temp": 85.0, "fan_speed": 1000.0}
        source, frame = service.compose(settings, readings, service.Rotation(), 0)
        self.assertEqual((source, frame.flashing), ("cpu_temp", True))
        readings["cpu_temp"] = 70.0
        self.assertEqual(
            service.compose(settings, readings, service.Rotation(), 0)[0],
            "fan_speed")


if __name__ == "__main__":
    unittest.main()
