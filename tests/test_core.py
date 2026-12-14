import tempfile
import unittest
from pathlib import Path
from unittest import mock

from gamdias_display import config, device, protocol, sensors, service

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
