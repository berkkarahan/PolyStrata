"""Report the pinned Python packages (and uv itself) that have a newer release.

A report only: it never changes a pin. requirements*.txt stay what setup installs; this tells
you which of their pins an update could move to. Run it from the checkout when you are thinking
about a pin change (any Python 3.10+ works, no .venv needed):

    python tools/check_pin_updates.py [--json]

Network: one GET per package to pypi.org/pypi/<name>/json, one to GitHub's releases API for the
pinned uv. A host that does not answer prints "unknown" for its rows and the run continues.
Version comparison: the numbers of the release only (2.5.3 vs 2.6.0). A pre-release or post
release of the pinned numbers counts as current, so a report never overstates.
"""

import argparse
import json
import re
import sys
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import gen_pyproject
import uv_bootstrap

ROOT = Path(__file__).resolve().parent.parent
PYPI = "https://pypi.org/pypi/{name}/json"
UV_LATEST = "https://api.github.com/repos/astral-sh/uv/releases/latest"


def norm(name: str) -> str:
    """The name PyPI keys a project under (PEP 503)."""
    return re.sub(r"[-_.]+", "-", name).lower()


def numeric(version: str) -> tuple:
    """The leading number groups of a version: 2.5.3 -> (2, 5, 3); a suffix (rc, post, a...) stops it."""
    out = []
    for part in version.strip().lower().split("."):
        m = re.match(r"\d+", part)
        if not m:
            break
        out.append(int(m.group(0)))
    return tuple(out) or (0,)


def newer(latest: str, pinned: str) -> bool:
    """True when latest's release numbers are greater than pinned's (zero-padded, so 2.5 is not
    newer than 2.5.3)."""
    a, b = numeric(latest), numeric(pinned)
    width = max(len(a), len(b))
    return a + (0,) * (width - len(a)) > b + (0,) * (width - len(b))


def pins() -> dict:
    """Every pin of the requirements files: {package: [{version, marker, source}], ...}."""
    out = {}
    for name in (*gen_pyproject.REQUIREMENTS, *gen_pyproject.EXTRAS):
        for line in gen_pyproject.parse(ROOT / name):
            spec, _, marker = line.partition(";")
            package, _, version = spec.partition("==")
            out.setdefault(norm(package.strip()), []).append(
                {"version": version.strip(), "marker": marker.strip(),
                 "source": "requirements.txt" if name == "requirements.txt" else name})
    return out


def pypi_latest(package: str):
    try:
        with urllib.request.urlopen(PYPI.format(name=package), timeout=30) as r:
            return json.load(r).get("info", {}).get("version")
    except Exception:                                        # noqa: BLE001 - offline: one "unknown" row
        return None


def uv_latest():
    try:
        req = urllib.request.Request(UV_LATEST, headers={"Accept": "application/vnd.github+json"})
        with urllib.request.urlopen(req, timeout=30) as r:
            return json.load(r).get("tag_name", "").lstrip("v") or None
    except Exception:                                        # noqa: BLE001 - offline: one "unknown" row
        return None


def report() -> dict:
    rows = []
    for package, entries in sorted(pins().items()):
        latest = pypi_latest(package)
        highest = max((e["version"] for e in entries), key=numeric)
        rows.append({"package": package, "pins": entries, "latest": latest,
                     "outdated": latest is not None and newer(latest, highest)})
    tag = uv_latest()
    rows.append({"package": "uv (the pinned release)", "pins": [{"version": uv_bootstrap.UV_VERSION,
                                                                "marker": "", "source": "tools/uv_bootstrap.py"}],
                 "latest": tag, "outdated": tag is not None and newer(tag, uv_bootstrap.UV_VERSION)})
    return {"rows": rows}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Which pinned packages have a newer release (a report; it changes nothing).")
    ap.add_argument("--json", action="store_true", help="one JSON object instead of the table")
    a = ap.parse_args(argv)
    data = report()
    if a.json:
        print(json.dumps(data, indent=1))
        return 0
    print(f"{'package':<24} {'pinned':<34} {'latest':<16} note")
    for row in data["rows"]:
        shown = ", ".join(f'{e["version"]}' + (f' ({e["marker"]})' if e["marker"] else "")
                          for e in row["pins"])
        shown = ", ".join(dict.fromkeys(shown.split(", ")))     # the same pin in two files once
        if len(shown) > 33:
            shown = shown[:32] + "..."
        note = "a newer release is out" if row["outdated"] else "current" if row["latest"] else "unknown (offline?)"
        print(f"{row['package']:<24} {shown:<34} {(row['latest'] or '-'):<16} {note}")
    stale = [r["package"] for r in data["rows"] if r["outdated"]]
    print("\n" + (f"{len(stale)} of {len(data['rows'])} could move up: {', '.join(stale)}"
                   if stale else "every pin is the newest release"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
