"""Source contracts for the customization page."""
import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def source(path):
    return (ROOT / path).read_text()


def body(qml, name):
    """The body of a top-level function of a QML object."""
    return re.search(r"\n    function %s\([^)]*\) \{(.*?)\n    \}\n" % name, qml, re.S).group(1)


class CustomizePageTest(unittest.TestCase):
    def setUp(self):
        self.panel = source("Panel.qml")
        self.page = source("components/CustomizePage.qml")

    def test_page_lists_every_switchable_setting_with_its_default(self):
        settings = json.loads(source("manifest.json"))["settings"]
        expected = {key: spec["default"] for key, spec in settings.items() if spec["type"] == "boolean"}
        listed = re.findall(r'key: "(\w+)", label: "[^"]+", fallback: (true|false)', self.page)
        self.assertEqual(len(listed), len(expected))
        self.assertEqual({key: value == "true" for key, value in listed}, expected)

    def test_switches_write_to_the_widget_entry(self):
        self.assertIn("persistSetting(option.key, !getSetting(option.key, option.fallback))", self.panel)
        self.assertIn("root.bar.shell.updateEntryInline(root.moduleName, entry)", self.panel)
        self.assertIn("root.panel.toggleOption(entry.modelData)", self.page)

    def test_saving_waits_until_the_switch_has_moved(self):
        # The shell stalls while it saves, so a tap must not write by itself.
        persist = body(self.panel, "persistSetting")
        self.assertNotIn("updateEntryInline", persist)
        self.assertIn("saveTimer.restart()", persist)
        self.assertIn("root.settings = entry", persist)
        self.assertIn("onTriggered: root.saveSettings()", self.panel)

    def test_page_opens_from_the_header_and_the_keyboard(self):
        self.assertIn("root.panel.openCustomize()", source("components/DeviceSection.qml"))
        self.assertIn('key === "o"', self.panel)

    def test_keys_do_not_reach_the_hidden_device_rows(self):
        handler = self.panel[self.panel.index("onTextKey:"):]
        guard = handler.index("if (root.customizing) {")
        self.assertLess(guard, handler.index('key === "u"'))
        self.assertLess(guard, handler.index('key === "p"'))
        self.assertIn("return", handler[guard:handler.index('if (key === "o")')])
        for name in ("moveDown", "moveUp", "moveLeft", "moveRight", "activate"):
            with self.subTest(function=name):
                self.assertTrue(body(self.panel, name).lstrip().startswith("if (customizing)"))

    def test_panel_reopens_on_the_main_page(self):
        self.assertIn("closeCustomize()", body(self.panel, "open"))
        self.assertIn("if (root.customizing) root.closeCustomize()", self.panel)


if __name__ == "__main__":
    unittest.main()
