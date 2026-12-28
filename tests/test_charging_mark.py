"""Source contracts for the charging mark on the bar icon."""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class ChargingMarkTest(unittest.TestCase):
    def setUp(self):
        self.bar = (ROOT / "BarWidget.qml").read_text()

    def test_charging_does_not_depend_on_the_percentage(self):
        declaration = re.search(r"property bool charging:(.*?)\n    readonly", self.bar, re.S).group(1)
        self.assertNotIn("showBarBattery", declaration)
        self.assertIn("root.hasBattery", declaration)
        self.assertIn("showBatteryStats !== false", declaration)
        self.assertIn("root.device.isCharging", declaration)

    def test_mark_follows_charging_in_the_theme_accent(self):
        self.assertIn("visible: root.charging && buttonItem.badgeFits", self.bar)
        self.assertIn("color: Commons.Color.accent", self.bar)


if __name__ == "__main__":
    unittest.main()
