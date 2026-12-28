"""Source contracts for the panel's margins and theme following."""
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SECTIONS = (
    "DeviceSection", "ActionToolbar", "ComposerSection",
    "MediaPlayerSection", "RemoteCommandsSection", "NetworkSection",
    "CustomizePage",
)


def section(name):
    return (ROOT / "components" / f"{name}.qml").read_text()


class PanelLayoutTest(unittest.TestCase):
    def test_sections_share_the_theme_content_inset(self):
        for name in SECTIONS:
            with self.subTest(section=name):
                self.assertIn("readonly property int inset: Style.spacing.controlPaddingX", section(name))

    def test_corners_follow_the_theme(self):
        for name in SECTIONS:
            with self.subTest(section=name):
                self.assertNotIn("radius: width / 2", section(name))

    def test_artwork_is_masked_to_the_rounded_corners(self):
        # `clip` alone cuts along the bounding box and leaves square corners.
        media = section("MediaPlayerSection")
        self.assertIn("maskSource: backdropMask", media)
        self.assertIn("maskSource: coverMask", media)


if __name__ == "__main__":
    unittest.main()
