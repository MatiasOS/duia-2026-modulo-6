"""The shared theme (``.streamlit/config.toml``) and the scoped CSS of the pages (``src/ui/theme.css``).

The theme changes type, sizes, radii and spacing, never a color, and keeps both appearances so
the page still follows the system's light or dark mode.
"""
import tomllib
import unittest

from src.infra.config import ROOT

CONFIG = ROOT / ".streamlit" / "config.toml"


def theme() -> dict:
    """The ``[theme]`` table of the config, with its nested sections."""
    return tomllib.loads(CONFIG.read_text(encoding="utf-8"))["theme"]


class ThemeTest(unittest.TestCase):
    def test_the_theme_keeps_streamlits_colors(self):
        def keys(table):
            for key, value in table.items():
                yield key
                if isinstance(value, dict):
                    yield from keys(value)

        self.assertEqual([key for key in keys(theme()) if "Color" in key], [])

    def test_dark_mode_keeps_following_the_system(self):
        self.assertIn("light", theme())
        self.assertIn("dark", theme())
