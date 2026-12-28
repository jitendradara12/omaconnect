"""Source contracts for the bar icon of a device that is not connected."""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class DisconnectedIconTest(unittest.TestCase):
    def setUp(self):
        self.bar = (ROOT / "BarWidget.qml").read_text()
        self.controller = (ROOT / "KdeConnectController.qml").read_text()
        self.service = (ROOT / "Service.qml").read_text()

    def test_disconnected_covers_no_device_unpaired_and_unreachable(self):
        declaration = re.search(r"property bool disconnected:(.*?)\n    readonly", self.bar, re.S).group(1)
        self.assertIn("!(device && device.paired && device.reachable)", declaration)

    def test_no_crossed_out_icon_before_the_first_scan(self):
        self.assertIn("service && service.scanned", self.bar)
        self.assertIn("property alias scanned: controller.scanned", self.service)
        apply_scan = self.controller.split("function applyScan(", 1)[1].split("function startAction(", 1)[0]
        self.assertIn("scanned = true", apply_scan)
        self.assertEqual(self.controller.count("scanned = "), 1)

    def test_bar_picks_the_crossed_out_icon(self):
        self.assertIn("root.disconnected ? root.service.deviceOfflineIcon(type)", self.bar)
        self.assertIn("return controller.deviceOfflineIcon(type)", self.service)

    def test_each_type_has_its_crossed_out_glyph(self):
        body = self.controller.split("function deviceOfflineIcon(type) {", 1)[1].split("\n    }", 1)[0]
        self.assertIn('if (t === "laptop") return "\U000F06E7"', body)
        self.assertIn('if (t === "desktop") return "\U000F0D90"', body)
        self.assertIn('if (t === "tv") return "\U000F083B"', body)
        self.assertTrue(body.rstrip().endswith('return "\U000F0950"'))


if __name__ == "__main__":
    unittest.main()
