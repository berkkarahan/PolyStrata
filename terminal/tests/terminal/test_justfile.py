"""The root justfile: core recipes exist for both Windows and Unix, and `just` parses and dry-runs them."""

from __future__ import annotations

import re
import shutil
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
JUSTFILE = ROOT / "justfile"
CORE_RECIPES = ("default", "setup", "run", "stop", "models", "launch", "update", "test")
PLATFORM_RECIPES = ("setup", "run", "stop", "models", "launch", "update", "test")


class JustfileTest(unittest.TestCase):
    def test_justfile_exists_and_declares_core_recipes(self):
        self.assertTrue(JUSTFILE.is_file(), f"missing {JUSTFILE}")
        text = JUSTFILE.read_text(encoding="utf-8")
        for name in CORE_RECIPES:
            self.assertRegex(text, rf"(?m)^{re.escape(name)}(?:\s|:)")
        for name in PLATFORM_RECIPES:
            for os_attr in ("[windows]", "[unix]"):
                pattern = rf"(?ms)^{re.escape(os_attr)}\s+(?:\[[a-z-]+\]\s+)*{re.escape(name)}(?:\s|:)"
                self.assertRegex(text, pattern, f"{name} is missing a {os_attr} recipe")

    def test_just_lists_and_dry_runs_all_recipes(self):
        just = shutil.which("just")
        if not just:
            self.skipTest("just is not installed")

        summary = subprocess.run([just, "--summary"], cwd=ROOT, capture_output=True, text=True, check=False)
        self.assertEqual(summary.returncode, 0, summary.stderr)
        names = set(summary.stdout.split())
        self.assertTrue(set(CORE_RECIPES).issubset(names), f"missing recipes in {names}")

        listed = subprocess.run([just, "--list", "--unsorted"], cwd=ROOT, capture_output=True, text=True, check=False)
        self.assertEqual(listed.returncode, 0, listed.stderr)
        for name in CORE_RECIPES:
            self.assertIn(name, listed.stdout)

        for args in (["setup"], ["run"], ["run", "flint"], ["stop"], ["stop", "--port", "8080"], ["models"], ["launch"], ["update"], ["test"]):
            dry = subprocess.run([just, "--dry-run", *args], cwd=ROOT, capture_output=True, text=True, check=False)
            self.assertEqual(dry.returncode, 0, f"dry-run {args} failed: {dry.stderr}")


if __name__ == "__main__":
    unittest.main()
