"""The cockpit's control bridge: the plain-Python calls the desktop window makes.

Every function reuses what the Terminal already has — launch presets, the launch
Runner, `strata_control.runtime` — and reads live numbers from the server's own HTTP
API once it runs. No new opinions about how the engine starts, no engine of its own.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

TERMINAL = Path(__file__).resolve().parents[1]
if str(TERMINAL) not in sys.path:
    sys.path.insert(0, str(TERMINAL))

_LOCK = threading.Lock()
_RUNS: dict[str, "_Run"] = {}                 # preset name -> the start this session made


class _Run:
    """One in-process launch: the launch Runner's own staged events, kept for the window."""

    def __init__(self, name: str):
        self.name = name
        self.cancel = threading.Event()
        self.thread: threading.Thread | None = None
        self.events: list[dict] = []
        self.began = time.time()
        self.state = "starting"               # starting | ready | stopped | failed
        self.error: str | None = None
        self.next: str | None = None

    def _record(self, event) -> None:
        with _LOCK:
            self.events.append({"stage": event.stage, "text": event.text, "pct": event.pct,
                                "level": event.level, "at": round(time.time() - self.began, 1)})
            if len(self.events) > 400:
                del self.events[: len(self.events) - 400]

    def go(self) -> None:
        from strata_cli.launch import runner, store
        try:
            s = store.load(self.name)
            r = runner.Runner(s, assume_yes=True, emit=self._record, cancel=self.cancel)
            result = r.run(start=True)
            with _LOCK:
                if result.serving:
                    self.state = "ready"
                else:
                    self.state = "stopped"
                    self.error = result.final_text or result.engine_problem
        except runner.LaunchError as e:
            with _LOCK:
                self.state = "stopped" if isinstance(e, runner.Cancelled) else "failed"
                self.error, self.next = e.text, e.next
        except Exception as e:                # noqa: BLE001 - the window shows it; it never crashes
            with _LOCK:
                self.state, self.error, self.next = "failed", f"{type(e).__name__}: {e}", None


# --------------------------------------------------------------------------- presets

def presets() -> list[dict]:
    """Every saved launch preset with its engine state, newest use first."""
    from strata_cli.launch import store
    out = []
    for s in store.list_presets():
        out.append({"name": s.name, "family": s.family, "model": s.model, "context": s.context,
                    "port": s.port, "state": status(s.name).get("state", "stopped")})
    return out


def read_preset(name: str) -> dict:
    """One preset's choices (its API key shown only as set or not) plus its engine state."""
    from strata_cli.launch import store
    s = store.load(name)
    d = s.to_dict(with_key=False)
    d["engine"] = status(name)
    return d


def save_preset(name: str, patch: dict | None) -> dict:
    """Change a preset's choices and save it. Unknown fields are dropped, as the wizard's own save is."""
    from strata_cli.launch import settings as S, store
    try:
        s = store.load(name, missing_ok=True)
    except Exception:                         # noqa: BLE001 - a damaged preset is replaced by an edit
        s = None
    s = s or S.LaunchSettings(name=name)
    data = s.to_dict()
    data.update(patch or {})
    s2 = S.LaunchSettings.from_dict(data)
    s2.name = name
    saved = store.save(s2, name)
    return {"ok": True, "name": name, "preset": saved.to_dict(with_key=False)}


def plan(name: str) -> dict:
    """What a start would do, and whether it fits: the launch wizard's own plan, headlessly.

    Nothing is downloaded and nothing is started. `events` carries the staged lines the
    wizard prints (the fit verdicts among them); `blocked` is set when the plan says no."""
    from strata_cli.launch import runner, store
    s = store.load(name)
    events: list[dict] = []
    r = None
    try:
        r = runner.Runner(s, assume_yes=True, emit=lambda e: events.append(
            {"stage": e.stage, "text": e.text, "pct": e.pct, "level": e.level}))
        out = r.plan()
    except Exception as e:                    # noqa: BLE001 - a plan that cannot be built still says why
        out = {"profile": name, "blocked": {"text": f"The plan could not be built: {e}", "next": None}}
    out["events"] = events
    if r is not None:
        try:
            r.run(start=False)
        except runner.LaunchError as e:
            out["blocked"] = {"text": e.text, "next": e.next}
        except Exception as e:                # noqa: BLE001 - a plan that cannot run still shows its lines
            out["blocked"] = {"text": f"{type(e).__name__}: {e}", "next": None}
    return out


# --------------------------------------------------------------------------- the engine

def start(name: str) -> dict:
    """Start the engine for a preset, in the background. The window polls status(name)."""
    run = _RUNS.get(name)
    if run is not None and run.thread is not None and run.thread.is_alive():
        return {"ok": False, "state": run.state, "error": "A start for this preset is already running."}
    run = _Run(name)
    with _LOCK:
        _RUNS[name] = run
    run.thread = threading.Thread(target=run.go, name=f"gui-start-{name}", daemon=True)
    run.thread.start()
    return {"ok": True, "state": "starting"}


def stop(name: str, timeout_s: int = 120) -> dict:
    """Stop the engine, and cancel this session's own start if one is running."""
    from strata_control import runtime
    run = _RUNS.get(name)
    if run is not None and run.thread is not None and run.thread.is_alive():
        run.cancel.set()
    return runtime.stop(name, timeout=timeout_s)


def status(name: str) -> dict:
    """The engine's state for one preset: the runtime's answer, with this session's start on top.

    `state` is one of stopped | starting | ready | failed | stale | unknown. `starting`
    carries the launch's staged events so the window can show what the start is doing."""
    from strata_control import runtime
    try:
        out = dict(runtime.status(name))
    except Exception as e:                    # noqa: BLE001
        out = {"ok": False, "state": "unknown", "error": str(e)}
    run = _RUNS.get(name)
    if run is not None:
        alive = run.thread is not None and run.thread.is_alive()
        with _LOCK:
            events = list(run.events)
        if alive:
            out["state"] = "starting"
            out["since_s"] = round(time.time() - run.began, 1)
            out["events"] = events[-14:]
        elif run.state == "failed" and out.get("state") in ("stopped", "stale", "unknown"):
            out["state"] = "failed"
            out["error"], out["next"] = run.error, run.next
        if events:
            out.setdefault("last_events", events[-8:])
    return out


def tail(name: str, n: int = 40) -> list[str]:
    """The last lines of the engine's own words: the runtime's server log, then the engine log."""
    lines: list[str] = []
    for path in _log_paths(name):
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        lines += [line for line in text.splitlines() if line.strip()]
    return lines[-max(1, n):]


# --------------------------------------------------------------------------- the running server

def server_data(name: str) -> dict:
    """The running server's own numbers: GET /v1/status and GET /api/requests on its port.

    `state` is "serving" when it answered, else "unreachable"; the API key, when the
    preset has one, is used for the request and is never returned."""
    from strata_cli.launch import store
    try:
        s = store.load(name)
    except Exception as e:                    # noqa: BLE001
        return {"state": "unreachable", "error": str(e)}
    port = int(s.port or 8095)
    headers = {"Authorization": f"Bearer {s.api_key}"} if s.api_key else {}
    out: dict[str, Any] = {"state": "unreachable"}
    for key, path in (("status", "/v1/status"), ("requests", "/api/requests")):
        try:
            req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", headers=headers)
            with urllib.request.urlopen(req, timeout=2) as r:
                out[key] = json.loads(r.read().decode("utf-8"))
                out["state"] = "serving"
        except (urllib.error.URLError, OSError, ValueError):
            pass
    return out


# --------------------------------------------------------------------------- this PC

def hardware() -> dict:
    """This PC: the graphics cards, the memory and the CPU, as the Terminal sees them."""
    try:
        from strata_control import tune_machine
        return {"memory": tune_machine.memory(), "gpus": tune_machine.gpus() or [], "cpu": tune_machine.cpu()}
    except Exception as e:                    # noqa: BLE001
        return {"error": str(e)}


def open_logs(name: str) -> dict:
    """Open the folder that holds this preset's logs, in the system's file manager."""
    paths = _log_paths(name)
    folder = paths[0].parent if paths else _fallback_dir(name)
    if not folder.exists():
        folder = folder.parent if folder.parent.exists() else Path.home()
    _open(folder)
    return {"ok": True, "folder": str(folder)}


def open_docs() -> dict:
    """Open the setup guide's folder, so a new user finds docs/AI_SETUP.md beside their install."""
    docs = TERMINAL.parent / "docs"
    _open(docs if docs.exists() else TERMINAL.parent)
    return {"ok": True, "folder": str(docs)}


# --------------------------------------------------------------------------- helpers

def _log_paths(name: str) -> list[Path]:
    out: list[Path] = []
    try:
        from strata_control import runtime
        out.append(runtime.runtime_dir() / f"{name}.server.log")
    except Exception:                         # noqa: BLE001
        pass
    cfg = _config(name)
    log = (cfg or {}).get("log")
    if log:
        out.append(Path(str(log)))
    return out


def _config(name: str) -> dict | None:
    """The launch profile JSON this preset ran with (launch-<slug> beside the profiles)."""
    try:
        from strata_cli.launch.settings import slug
        from strata_control import profiles
        path = profiles.profile_dir() / f"strata-launch-{slug(name)}.json"
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except Exception:                         # noqa: BLE001
        return None


def _fallback_dir(name: str) -> Path:
    try:
        from strata_control import runtime
        return runtime.runtime_dir()
    except Exception:                         # noqa: BLE001
        return TERMINAL


def _open(path: Path) -> None:
    try:
        if os.name == "nt":
            os.startfile(str(path))           # noqa: S606 - the user's own folder, on their click
        elif sys.platform == "darwin":
            subprocess.Popen(["open", str(path)])
        else:
            subprocess.Popen(["xdg-open", str(path)])
    except OSError:
        pass
