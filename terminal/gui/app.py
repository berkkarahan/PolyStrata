"""The desktop window: pywebview over the cockpit page, with the bridge as its js_api.

Run it with `python terminal/gui/app.py` (from the terminal/ folder works too). The page is
served from a tiny local server for the terminal folder (127.0.0.1 only, a free port), so the
shared styles in serve/web load beside it; the page calls window.pywebview.api.<method>() and
every method returns a JSON-able dict, so the page's own code stays testable in a browser.
"""

from __future__ import annotations

import sys
import threading
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

TERMINAL = Path(__file__).resolve().parents[1]
if str(TERMINAL) not in sys.path:
    sys.path.insert(0, str(TERMINAL))

from gui import bridge                      # noqa: E402 - after the path is set


class _QuietHandler(SimpleHTTPRequestHandler):
    def log_message(self, *a):              # the window's page loads are not console news
        pass


def _page_server() -> int:
    """Serve the terminal folder on 127.0.0.1 (a free port): the page at /gui/web/index.html and,
    beside it, the shared tokens and components in /serve/web/. The page only reads its own files."""
    handler = partial(_QuietHandler, directory=str(TERMINAL))
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=httpd.serve_forever, daemon=True, name="gui-page").start()
    return httpd.server_address[1]


class Api:
    """The page's calls. Every method returns a plain dict; pywebview makes each a promise."""

    def presets(self) -> dict:
        return {"presets": bridge.presets()}

    def read_preset(self, name: str) -> dict:
        return bridge.read_preset(name)

    def save_preset(self, name: str, patch: dict) -> dict:
        return bridge.save_preset(name, patch)

    def presets_rename(self, old: str, new: str) -> dict:
        return bridge.presets_rename(old, new)

    def presets_copy(self, old: str, new: str) -> dict:
        return bridge.presets_copy(old, new)

    def presets_delete(self, name: str) -> dict:
        return bridge.presets_delete(name)

    def catalog(self, name: str | None = None) -> dict:
        return bridge.catalog(name)

    def contexts(self, family: str | None = None, model: str | None = None) -> dict:
        return bridge.contexts(family, model)

    def plan(self, name: str) -> dict:
        return bridge.plan(name)

    def plan_choices(self, name: str | None = None, patch: dict | None = None) -> dict:
        return bridge.plan_choices(name, patch)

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
    port = _page_server()
    webview.create_window("PolyStrata", f"http://127.0.0.1:{port}/gui/web/index.html", js_api=Api(),
                          width=1440, height=900, min_size=(1024, 640))
    webview.start()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
