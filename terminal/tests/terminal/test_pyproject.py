"""The checked-in pyproject.toml is the generated image of the requirements files: a pin changed
without regenerating fails here, and every generated pin is exactly the requirements pin."""

import json
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]                  # terminal/
sys.path.insert(0, str(ROOT / "tools"))

import gen_pyproject as gen                                 # noqa: E402


def norm(name):
    return re.sub(r"[-_.]+", "-", name).lower()


class GeneratedImage(unittest.TestCase):
    def setUp(self):
        self.text = (ROOT / "pyproject.toml").read_text(encoding="utf-8")

    def test_the_checked_in_file_is_what_the_requirements_generate(self):
        self.assertEqual(self.text, gen.render(),
                         "pyproject.toml is out of date: run python tools/gen_pyproject.py")

    def test_every_requirements_pin_is_in_the_image_verbatim(self):
        """The generator's job: the same pin, markers included, one TOML literal string per line."""
        for name in (*gen.REQUIREMENTS, *gen.EXTRAS):
            for line in gen.parse(ROOT / name):
                with self.subTest(name, pin=line):
                    self.assertIn(f"'{line}',", self.text, f"a pin lost or rewritten for {name}")

    def test_every_group_of_the_optional_files_is_there(self):
        for name in gen.EXTRAS:
            group = name[len("requirements-"):-len(".txt")]
            if gen.parse(ROOT / name):
                with self.subTest(group):
                    self.assertRegex(self.text, rf"(?m)^\[project\.optional-dependencies\]\n(?:.+\n)*?{group} = \[")

    def test_the_terminal_is_not_a_package(self):
        """No [build-system] section: nothing may build or install the Terminal itself; uv installs
        the dependencies alone."""
        self.assertNotRegex(self.text, r"(?m)^\[build-system\]")
        self.assertIn("package = false", self.text)
        self.assertIn('requires-python = ">=3.10"', self.text)

    def test_the_version_is_the_release_the_docs_describe(self):
        """A static version so uv never calls a build backend for this folder (uv issue #22932);
        it must stay the Terminal version of the release the docs describe."""
        release = json.loads((ROOT.parent / "docs" / "data" / "release.json").read_text(encoding="utf-8"))
        self.assertIn(f'version = "{release["terminal_version"]}"', self.text)

    def test_the_uv_pins_of_the_launchers_and_the_module_agree(self):
        """One pinned uv release: setup.sh, START-HERE.bat and tools/uv_bootstrap.py say the same
        version, and each launcher carries the SHA-256 pins of the targets it downloads."""
        import uv_bootstrap
        self.assertIn(uv_bootstrap.UV_VERSION, (ROOT.parent / "START-HERE.bat").read_text(encoding="utf-8"))
        self.assertIn(uv_bootstrap.UV_VERSION, (ROOT.parent / "setup.sh").read_text(encoding="utf-8"))
        bat = (ROOT.parent / "START-HERE.bat").read_text(encoding="utf-8")
        self.assertIn(uv_bootstrap.ARCHIVES["windows-x86_64"][1], bat)     # the only build it fetches
        sh = (ROOT.parent / "setup.sh").read_text(encoding="utf-8")
        for target in ("macos-arm64", "macos-x86_64", "linux-x86_64", "linux-aarch64",
                       "linux-x86_64-musl", "linux-aarch64-musl"):
            with self.subTest(target):
                self.assertIn(uv_bootstrap.ARCHIVES[target][1], sh)


if __name__ == "__main__":
    unittest.main()
