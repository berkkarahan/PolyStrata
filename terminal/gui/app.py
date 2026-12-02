"""The desktop window: pywebview over the cockpit page, with the bridge as its js_api.

Run it with `python terminal/gui/app.py` (from the terminal/ folder works too). The
window loads web/index.html; the page calls window.pywebview.api.<method>() and every
method returns a JSON-able dict, so the page's own code stays testable in a browser.
"""

from __future__ import annotations

import sys
from pathlib import Path

TERMINAL = Path(__file__).resolve().parents[1]
if str(TERMINAL) not in sys.path:
    sys.path.insert(0, str(TERMINAL))

from gui import bridge                      # noqa: E402 - after the path is set


class Api:
    """The page's calls. Every method returns a plain dict; pywebview makes each a promise."""

    def presets(self) -> dict:
        return {"presets": bridge.presets()}

    def read_preset(self, name: str) -> dict:
        return bridge.read_preset(name)

    def save_preset(self, name: str, patch: dict) -> dict:
        return bridge.save_preset(name, patch)

    def plan(self, name: str) -> dict:
        return bridge.plan(name)

    def start(self, name: str) -> dict:
        return bridge.start(name)

    def stop(self, name: str) -> dict:
        return bridge.stop(name)

    def status(self, name: str) -> dict:
        return bridge.status(name)

    def tail(self, name: str, n: int = 40) -> dict:
        return {"lines": bridge.tail(name, n)}

    def server_data(self, name: str) -> dict:
        return bridge.server_data(name)

    def hardware(self) -> dict:
        return bridge.hardware()

    def open_logs(self, name: str) -> dict:
        return bridge.open_logs(name)

    def open_docs(self) -> dict:
        return bridge.open_docs()


def main() -> int:
    try:
        import webview
    except ImportError:
        print("The desktop window needs pywebview. Install it once with:"
              "  uv pip install -r terminal/requirements-gui.txt (in the terminal folder, where setup made .venv)")
        return 6
    page = Path(__file__).resolve().parent / "web" / "index.html"
    webview.create_window("PolyStrata", str(page), js_api=Api(),
                          width=1440, height=900, min_size=(1024, 640))
    webview.start()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
