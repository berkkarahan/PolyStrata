"""The pinned uv: the pin table, the target this machine is, and the fetch (hash checked, nothing
kept from a bad download). Offline: the network calls are fixtures."""

import hashlib
import io
import os
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]                  # terminal/
sys.path.insert(0, str(ROOT / "tools"))

import uv_bootstrap                                         # noqa: E402


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class PinTable(unittest.TestCase):
    def test_every_target_has_a_64_hex_digest_and_a_file_name(self):
        self.assertEqual(
            sorted(uv_bootstrap.ARCHIVES),
            ["linux-aarch64", "linux-aarch64-musl", "linux-x86_64", "linux-x86_64-musl",
             "macos-arm64", "macos-x86_64", "windows-arm64", "windows-x86_64"])
        for key, (name, digest) in uv_bootstrap.ARCHIVES.items():
            with self.subTest(key):
                self.assertRegex(name, r"^uv-[a-z0-9_-]+\.(zip|tar\.gz)$")
                self.assertRegex(digest, r"^[0-9a-f]{64}$")

    def test_one_pinned_release_for_every_caller(self):
        """The launchers and the module pin the same uv release."""
        bat = (ROOT.parent / "START-HERE.bat").read_text(encoding="utf-8")
        sh = (ROOT.parent / "setup.sh").read_text(encoding="utf-8")
        for text in (bat, sh):
            with self.subTest(text[:20]):
                self.assertIn(uv_bootstrap.UV_VERSION, text)


class Triple(unittest.TestCase):
    def setUp(self):
        os.environ.pop("STRATA_UV_TRIPLE", None)
        self.addCleanup(os.environ.pop, "STRATA_UV_TRIPLE", None)

    def test_the_override_wins(self):
        os.environ["STRATA_UV_TRIPLE"] = "linux-x86_64-musl"
        self.assertEqual(uv_bootstrap.triple(), "linux-x86_64-musl")

    def test_windows_reads_the_processor_architecture(self):
        with mock.patch.dict(os.environ, {"PROCESSOR_ARCHITECTURE": "AMD64"}), \
                mock.patch.object(uv_bootstrap.sys, "platform", "win32"):
            self.assertEqual(uv_bootstrap.triple(), "windows-x86_64")
        with mock.patch.dict(os.environ, {"PROCESSOR_ARCHITECTURE": "ARM64"}), \
                mock.patch.object(uv_bootstrap.sys, "platform", "win32"):
            self.assertEqual(uv_bootstrap.triple(), "windows-arm64")

    def test_the_mac_target_by_machine_and_linux_by_nixos(self):
        with mock.patch.object(uv_bootstrap.platform, "machine", return_value="arm64"), \
                mock.patch.object(uv_bootstrap.sys, "platform", "darwin"):
            self.assertEqual(uv_bootstrap.triple(), "macos-arm64")
        with mock.patch.object(uv_bootstrap.platform, "machine", return_value="x86_64"), \
                mock.patch.object(uv_bootstrap.sys, "platform", "linux"), \
                mock.patch.object(uv_bootstrap, "_nixos", return_value=True):
            self.assertEqual(uv_bootstrap.triple(), "linux-x86_64-musl")


class Find(unittest.TestCase):
    def setUp(self):
        os.environ.pop("STRATA_NO_UV", None)
        self.addCleanup(os.environ.pop, "STRATA_NO_UV", None)
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        # The dev box's own uv (on PATH, or installed for another project) stays out of these tests.
        p = mock.patch.object(uv_bootstrap.shutil, "which", return_value=None)
        p.start()
        self.addCleanup(p.stop)

    def test_the_uv_on_path_is_used_first(self):
        with mock.patch.object(uv_bootstrap.shutil, "which", return_value="/opt/tools/bin/uv"), \
                mock.patch.object(uv_bootstrap, "_usable", return_value=True):
            self.assertEqual(uv_bootstrap.find(self.root), Path("/opt/tools/bin/uv"))

    def test_strata_no_uv_disables_everything(self):
        os.environ["STRATA_NO_UV"] = "1"
        with mock.patch.object(uv_bootstrap.shutil, "which", return_value="/opt/tools/bin/uv"):
            self.assertIsNone(uv_bootstrap.find(self.root))

    def test_the_pinned_copy_in_the_cache_is_used_without_the_network(self):
        entry = ("uv-x86_64-unknown-linux-gnu.tar.gz", sha256(b"a pinned uv binary"))
        exe = "uv.exe" if os.name == "nt" else "uv"
        with mock.patch.object(uv_bootstrap, "ARCHIVES", {"linux-x86_64": entry}), \
                mock.patch.object(uv_bootstrap, "_usable", return_value=True), \
                mock.patch.object(uv_bootstrap, "_fetch", side_effect=AssertionError("must not fetch")):
            kept = self.root / ".uv" / exe
            kept.parent.mkdir()
            kept.write_bytes(b"a pinned uv binary")
            self.assertEqual(uv_bootstrap.find(self.root, triple_key="linux-x86_64"), kept)

    def test_a_cache_that_is_not_the_pin_is_refetched(self):
        entry = ("uv-x86_64-unknown-linux-gnu.tar.gz", sha256(b"a pinned uv binary"))
        exe = "uv.exe" if os.name == "nt" else "uv"
        calls = []
        with mock.patch.object(uv_bootstrap, "ARCHIVES", {"linux-x86_64": entry}), \
                mock.patch.object(uv_bootstrap, "_usable", return_value=True), \
                mock.patch.object(uv_bootstrap, "_fetch", side_effect=lambda *a, **k: calls.append(a) or "fetched"):
            kept = self.root / ".uv" / exe
            kept.parent.mkdir()
            kept.write_bytes(b"something else")
            self.assertEqual(uv_bootstrap.find(self.root, triple_key="linux-x86_64"), "fetched")
            self.assertEqual(len(calls), 1)

    def test_a_fetch_failure_returns_none(self):
        with mock.patch.object(uv_bootstrap, "_fetch", return_value=None):
            self.assertIsNone(uv_bootstrap.find(self.root, triple_key="linux-x86_64"))


class Fetch(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        os.environ.pop("STRATA_UV_BASE", None)
        self.addCleanup(os.environ.pop, "STRATA_UV_BASE", None)

    def test_the_pinned_archive_is_unpacked_and_kept(self):
        archive = io.BytesIO()
        with zipfile.ZipFile(archive, "w") as z:
            z.writestr("uv-x86_64-pc-windows-msvc/uv.exe", b"the uv program")
        entry = ("uv-x86_64-pc-windows-msvc.zip", sha256(archive.getvalue()))
        with mock.patch.object(uv_bootstrap, "ARCHIVES", {"linux-x86_64-musl": entry}), \
                mock.patch.object(uv_bootstrap.urllib.request, "urlopen", return_value=_FakeResponse(archive.getvalue())):
            got = uv_bootstrap._fetch(self.root, "linux-x86_64-musl", lambda *a, **k: None)
        self.assertEqual(got, self.root / ".uv" / "uv.exe")
        self.assertEqual(got.read_bytes(), b"the uv program")
        self.assertEqual([p.name for p in (self.root / ".uv").iterdir()], ["uv.exe"], "nothing else is kept")

    def test_a_download_that_is_not_the_pin_is_thrown_away(self):
        entry = ("uv-x86_64-pc-windows-msvc.zip", sha256(b"the real archive"))
        with mock.patch.object(uv_bootstrap, "ARCHIVES", {"linux-x86_64-musl": entry}), \
                mock.patch.object(uv_bootstrap.urllib.request, "urlopen", return_value=_FakeResponse(b"not the archive")):
            self.assertIsNone(uv_bootstrap._fetch(self.root, "linux-x86_64-musl", lambda *a, **k: None))
        self.assertEqual(list((self.root / ".uv").iterdir()), [], "a bad download keeps nothing")

    def test_an_unreachable_host_returns_none(self):
        entry = ("uv-x86_64-pc-windows-msvc.zip", sha256(b"the real archive"))
        with mock.patch.object(uv_bootstrap, "ARCHIVES", {"linux-x86_64-musl": entry}), \
                mock.patch.object(uv_bootstrap.urllib.request, "urlopen", side_effect=OSError("no route")):
            self.assertIsNone(uv_bootstrap._fetch(self.root, "linux-x86_64-musl", lambda *a, **k: None))

    def test_an_archive_without_the_uv_program_is_rejected(self):
        archive = io.BytesIO()
        with zipfile.ZipFile(archive, "w") as z:
            z.writestr("readme.txt", b"nothing here")
        entry = ("uv-x86_64-pc-windows-msvc.zip", sha256(archive.getvalue()))
        with mock.patch.object(uv_bootstrap, "ARCHIVES", {"linux-x86_64-musl": entry}), \
                mock.patch.object(uv_bootstrap.urllib.request, "urlopen", return_value=_FakeResponse(archive.getvalue())):
            self.assertIsNone(uv_bootstrap._fetch(self.root, "linux-x86_64-musl", lambda *a, **k: None))
        self.assertEqual(list((self.root / ".uv").iterdir()), [])


class _FakeResponse:
    def __init__(self, data: bytes):
        self._data = data

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def read(self):
        return self._data


if __name__ == "__main__":
    unittest.main()
