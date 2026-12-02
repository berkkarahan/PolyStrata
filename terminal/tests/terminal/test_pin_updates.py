"""The update checker's offline parts: version comparison and pin collection. Nothing here talks
to the network (the live check is the opt-in tool itself)."""

import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]                  # terminal/
sys.path.insert(0, str(ROOT / "tools"))

import check_pin_updates as c                               # noqa: E402
import uv_bootstrap                                         # noqa: E402


class VersionCompare(unittest.TestCase):
    def test_a_greater_release_is_newer(self):
        for latest, pinned in (("2.6.0", "2.5.3"), ("2.5.10", "2.5.3"), ("13.1.0", "13.0.0"), ("1.0", "0.9.9")):
            with self.subTest(latest=latest, pinned=pinned):
                self.assertTrue(c.newer(latest, pinned))

    def test_the_same_release_is_not_newer_whatever_its_suffix(self):
        """A pre-release or a post release of the pinned numbers must not be reported as newer: the
        report never overstates."""
        for latest, pinned in (("2.5.3", "2.5.3"), ("2.5.3.post1", "2.5.3"), ("2.5.3rc1", "2.5.3"),
                               ("2.5", "2.5.3"), ("2.5.3", "2.5.3.dev4")):
            with self.subTest(latest=latest, pinned=pinned):
                self.assertFalse(c.newer(latest, pinned))

    def test_an_older_release_is_not_newer(self):
        self.assertFalse(c.newer("2.5.2", "2.5.3"))


class Pins(unittest.TestCase):
    def test_every_requirements_pin_is_collected_with_its_marker(self):
        pins = c.pins()
        self.assertIn("numpy", pins)
        self.assertEqual([e["version"] for e in pins["numpy"]], ["2.5.3", "2.4.6", "2.2.6"])
        self.assertIn("sys_platform", pins["colorama"][0]["marker"])
        self.assertIn("textual", pins)
        self.assertIn("pywebview", pins)                    # the GUI group

    def test_the_uv_pin_is_one_row_of_the_report(self):
        """report() with the network stubbed: the pinned uv is its own row, and the current release
        is not called outdated."""
        with mock.patch.object(c, "pypi_latest", return_value="9.9.9"), \
                mock.patch.object(c, "uv_latest", return_value=uv_bootstrap.UV_VERSION):
            rows = c.report()["rows"]
        uv = [r for r in rows if r["package"].startswith("uv")][0]
        self.assertEqual(uv["pins"][0]["version"], uv_bootstrap.UV_VERSION)
        self.assertFalse(uv["outdated"])


if __name__ == "__main__":
    unittest.main()
