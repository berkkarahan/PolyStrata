"""uv for PolyStrata's Python environments: find it, or fetch a pinned copy.

setup.py and tools/strata_mcp.py ask this module for uv before they make a .venv or install
packages into one. uv already on PATH is used as it is; without one, the pinned release below
is downloaded, checked against its SHA-256, and kept in <root>/.uv/, so a PC that installed
once never needs the network for uv again. Nothing here needs anything beyond the standard
library: it runs before setup has made a .venv.

STRATA_NO_UV=1 turns uv off: every caller falls back to Python's own venv module and pip.
STRATA_UV_BASE replaces the download host (a mirror of the GitHub release folder).
"""

import hashlib
import os
import platform
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import urllib.request
import zipfile
from pathlib import Path

UV_VERSION = "0.13.10"
DEFAULT_BASE = "https://github.com/astral-sh/uv/releases/download/" + UV_VERSION

# The archive of one target, and the SHA-256 the uv project publishes for it (the release's
# sha256.sum). A download whose hash differs is thrown away: nothing from it is run.
ARCHIVES = {
    "windows-x86_64": ("uv-x86_64-pc-windows-msvc.zip",
                       "297b3881fe1adfb922becc2c1613202abb41dc83ea5ff43d472aa087ca1f8683"),
    "windows-arm64": ("uv-aarch64-pc-windows-msvc.zip",
                      "f223bcd3fa010174ffeeb885cc1d5334bb81388640c65baa5b8b42b47017337e"),
    "macos-arm64": ("uv-aarch64-apple-darwin.tar.gz",
                    "e419bf07533bdbf48795fc793601c834dd79db57a8c49ce8e25cfe3a8639958d"),
    "macos-x86_64": ("uv-x86_64-apple-darwin.tar.gz",
                     "153e03197588204c04fc4c81cc4bafbfa4280222a385e4ee36a87aeec0ae63b4"),
    "linux-x86_64": ("uv-x86_64-unknown-linux-gnu.tar.gz",
                     "bf65ac1a0af10f92c522d91ac096c7c0a39657647b155577e7836c2cbbb4526c"),
    "linux-aarch64": ("uv-aarch64-unknown-linux-gnu.tar.gz",
                      "14590f644805a6234ffe071154340669e38137f38e60aa9629690119704107d2"),
    # Statically linked builds for the systems whose loader the gnu build cannot find (NixOS).
    "linux-x86_64-musl": ("uv-x86_64-unknown-linux-musl.tar.gz",
                          "5597970380083a340b7983af05a84824b4db1c62b7059c796935b7fd6dc95fd2"),
    "linux-aarch64-musl": ("uv-aarch64-unknown-linux-musl.tar.gz",
                           "68174084fe40b6300361c5b2038066120dc62c92920c22a0f31f6fc74b066b57"),
}

# uv on PATH older than this does not know the flags the callers use (--managed-python, --python).
MIN_VERSION = (0, 4)


def disabled() -> bool:
    """STRATA_NO_UV=1: every caller falls back to Python's own venv module and pip."""
    return (os.environ.get("STRATA_NO_UV") or "").strip() == "1"


def _nixos() -> bool:
    try:
        return "id=nixos" in Path("/etc/os-release").read_text(encoding="utf-8", errors="replace").lower()
    except OSError:
        return False


def triple() -> str:
    """The target this interpreter runs on (an ARCHIVES key). STRATA_UV_TRIPLE overrides it (tests)."""
    forced = (os.environ.get("STRATA_UV_TRIPLE") or "").strip()
    if forced:
        return forced
    if sys.platform == "win32":
        arch = (os.environ.get("PROCESSOR_ARCHITEW6432") or os.environ.get("PROCESSOR_ARCHITECTURE") or "").lower()
        return "windows-arm64" if "arm" in arch else "windows-x86_64"
    arm = platform.machine().lower().startswith(("arm64", "aarch64"))
    if sys.platform == "darwin":
        return "macos-arm64" if arm else "macos-x86_64"
    return "linux-" + ("aarch64" if arm else "x86_64") + ("-musl" if _nixos() else "")


def _version(exe) -> tuple:
    try:
        done = subprocess.run([str(exe), "--version"], capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return ()
    m = re.search(r"(\d+)\.(\d+)", done.stdout or "") if done.returncode == 0 else None
    return tuple(int(x) for x in m.groups()) if m else ()


def _usable(exe) -> bool:
    """A uv that runs, and is new enough for the flags the callers pass."""
    v = _version(exe)
    return bool(v) and v >= MIN_VERSION


def find(root, say=None, triple_key=None):
    """A uv that can be run now: on PATH, then the copy this module keeps in <root>/.uv, then a
    pinned download. None when there is none and none could be fetched: every caller then falls
    back to Python's own venv module and pip."""
    say = say or (lambda *a, **k: None)
    if disabled():
        return None
    key = triple_key or triple()
    exe = "uv.exe" if os.name == "nt" else "uv"
    on_path = shutil.which(exe)
    if on_path and _usable(on_path):
        return Path(on_path)
    kept = Path(root) / ".uv" / exe
    if kept.exists():
        expected = ARCHIVES.get(triple_key or triple())
        if expected and hashlib.sha256(kept.read_bytes()).hexdigest() == expected[1] and _usable(kept):
            return kept
        say(f"  ({kept} is not the pinned uv {UV_VERSION}: fetching it again)")
    return _fetch(root, key, say)


def _fetch(root, key, say):
    """The pinned release, checked against its SHA-256 before anything of it is kept."""
    entry = ARCHIVES.get(key)
    if entry is None:
        say("  (uv has no pinned build for this machine)")
        return None
    name, digest = entry
    base = (os.environ.get("STRATA_UV_BASE") or "").strip().rstrip("/") or DEFAULT_BASE
    dest = Path(root) / ".uv"
    try:
        dest.mkdir(parents=True, exist_ok=True)
        say(f"  Fetching uv {UV_VERSION} ({name}) ...")
        with urllib.request.urlopen(f"{base}/{name}", timeout=120) as r:
            data = r.read()
    except Exception as e:                                   # noqa: BLE001 - any failure: fall back
        say(f"  (uv could not be fetched: {e})")
        return None
    if hashlib.sha256(data).hexdigest() != digest:
        say("  (the uv download does not match its SHA-256 pin: it was thrown away)")
        return None
    exe = "uv.exe" if os.name == "nt" else "uv"
    try:
        with tempfile.TemporaryDirectory(dir=dest) as work:
            archive = Path(work) / name
            archive.write_bytes(data)
            member = _uv_member(archive, exe)
            target = dest / exe
            target.write_bytes(member)
            if os.name != "nt":
                target.chmod(0o755)
    except Exception as e:                                   # noqa: BLE001 - unpack failed: fall back
        say(f"  (uv could not be unpacked: {e})")
        (dest / exe).unlink(missing_ok=True)
        return None
    return dest / exe


def _uv_member(archive: Path, exe: str) -> bytes:
    """The uv program inside the release archive (a zip on Windows, a tar.gz elsewhere)."""
    if archive.name.endswith(".zip"):
        with zipfile.ZipFile(archive) as z:
            for info in z.infolist():
                if Path(info.filename).name == exe:
                    return z.read(info)
    else:
        with tarfile.open(archive) as t:
            for info in t.getmembers():
                if info.isfile() and Path(info.name).name == exe:
                    return t.extractfile(info).read()
    raise LookupError(f"no {exe} in {archive.name}")
