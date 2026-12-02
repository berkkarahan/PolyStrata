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


def presets_rename(old: str, new: str) -> dict:
    """The same choices under a new name; the old file is removed. The API key comes along."""
    from strata_cli.launch import store
    if (new or "") == old:
        return {"ok": True, "name": old}
    try:
        s = store.load(old)
        store.check_name(new)
        if store.load(new, missing_ok=True) is not None:
            return {"ok": False, "error": f"A preset called '{new}' already exists."}
    except Exception as e:                    # noqa: BLE001 - PresetError's words are for the user
        return {"ok": False, "error": str(e)}
    store.save(s, new)
    store.delete(old)
    return {"ok": True, "name": new}


def presets_copy(old: str, new: str) -> dict:
    """A second preset with the same choices (the API key comes along, privately)."""
    from strata_cli.launch import store
    try:
        s = store.load(old)
        store.check_name(new)
        if store.load(new, missing_ok=True) is not None:
            return {"ok": False, "error": f"A preset called '{new}' already exists."}
    except Exception as e:                    # noqa: BLE001
        return {"ok": False, "error": str(e)}
    store.save(s, new)
    return {"ok": True, "name": new}


def presets_delete(name: str) -> dict:
    """Delete a saved preset. The engine, the model files and the other presets are not touched."""
    from strata_cli.launch import store
    try:
        store.delete(name)
    except Exception as e:                    # noqa: BLE001 - PresetError's words are for the user
        return {"ok": False, "error": str(e)}
    return {"ok": True}


def plan(name: str) -> dict:
    """What a start would do with a preset's saved choices, and whether it fits: the launch
    wizard's own plan, headlessly.

    Nothing is downloaded and nothing is started. `events` carries the staged lines the
    wizard prints (the fit verdicts among them); `blocked` is set when the plan says no."""
    from strata_cli.launch import store
    return _plan_settings(store.load(name))


def plan_choices(name: str | None, patch: dict | None) -> dict:
    """The same plan for choices that are not saved yet: the preset's choices with `patch` on
    top, planned in memory. Nothing is saved, downloaded or started."""
    from strata_cli.launch import settings as S, store
    s = None
    if name:
        try:
            s = store.load(name, missing_ok=True)
        except Exception:                     # noqa: BLE001 - a damaged preset still plans from the defaults
            s = None
    s = s or S.LaunchSettings(name=name or "draft")
    data = s.to_dict()
    data.update(patch or {})
    s2 = S.LaunchSettings.from_dict(data)
    s2.name = s.name or name or "draft"
    return _plan_settings(s2)


def _plan_settings(s) -> dict:
    """`Runner.plan` plus the wizard's staged lines: the one plan for a preset and for a draft.

    The plan never downloads: the wizard fetches nothing before a confirmed start, and neither
    does this. When the plan says a start would fetch anything, the staged pre-flight run is left
    out (its lines would end in the download pump) and the plan's own download words carry the
    answer; the start itself re-checks everything before it fetches anything."""
    from strata_cli.launch import runner
    events: list[dict] = []
    r = None
    try:
        r = runner.Runner(s, assume_yes=True, emit=lambda e: events.append(
            {"stage": e.stage, "text": e.text, "pct": e.pct, "level": e.level}))
        out = r.plan()
    except Exception as e:                    # noqa: BLE001 - a plan that cannot be built still says why
        out = {"profile": getattr(s, "name", "") or "",
               "blocked": {"text": f"The plan could not be built: {e}", "next": None}}
    out["events"] = events
    if r is not None:
        needs_download = float((out.get("download") or {}).get("gb") or 0) >= 0.05
        if needs_download:
            dl = out["download"]
            out["events"].append({"stage": "model", "pct": None, "level": "info",
                                  "text": dl.get("text") or f"About {float(dl.get('gb') or 0):.0f} GB would be downloaded by a start."})
        else:
            result: dict = {}

            def _run() -> None:
                try:
                    r.run(start=False)
                except runner.LaunchError as e:            # noqa: BLE001 - the plan's own refusal
                    result["blocked"] = {"text": e.text, "next": e.next}
                except Exception as e:                     # noqa: BLE001 - a plan that cannot run still shows its lines
                    result["blocked"] = {"text": f"{type(e).__name__}: {e}", "next": None}

            cancel = getattr(r, "cancel", None) or threading.Event()
            r.cancel = cancel
            worker = threading.Thread(target=_run, name="gui-plan", daemon=True)
            worker.start()
            if not worker.join(_PLAN_RUN_TIMEOUT_S):
                cancel.set()
                worker.join(3.0)
                result.setdefault("blocked", {
                    "text": "The plan is taking too long to work out. The start itself checks this computer "
                            "before it fetches anything.", "next": None})
            if "blocked" in result:
                out["blocked"] = result["blocked"]
    return out


#: The pre-flight run of a plan gets this long; then the window is told, not stranded.
_PLAN_RUN_TIMEOUT_S = 25.0


# --------------------------------------------------------------------------- the model catalog

_VERDICT_RANK = {"fits": 0, "tight": 1, "slower": 2, "disk": 3, "no": 4}


def _model_sort_key(row: dict, idx: int) -> tuple:
    """Recommended display order: current preset -> recommended pick -> installed ->
    hardware fit (fits -> tight -> slower -> disk -> no) -> regular before experimental ->
    setup.py's catalog/provider order."""
    return (
        not row["current"],
        not row["recommended"],
        not row["installed"],
        _VERDICT_RANK.get(row["verdict"], 5),
        bool(row["experimental"]),
        idx,
    )


def _row_dict(r, current) -> dict:
    """One model row for the window: the wizard's own words and figures, nothing computed here."""
    fit_gb = float(getattr(r, "fit_gb", 0) or r.memory_gb or 0)
    return {"family": r.family, "family_title": r.family_title, "model": r.model, "title": r.title,
            "about": getattr(r, "about", "") or "",
            "installed": r.installed, "recommended": r.recommended, "verdict": r.verdict,
            "words": r.words, "sentence": r.sentence, "download_gb": round(r.download_gb, 1),
            "memory_gb": round(r.memory_gb, 1), "fit_gb": round(fit_gb, 1),
            "experimental": r.experimental, "images": r.images,
            "own": False, "current": current == (r.family, r.model)}


def catalog(name: str | None = None) -> dict:
    """The model choices for this computer, as the launch wizard sees them.

    `rows` carries every available model from setup, sorted in recommended order: the preset's own
    model first, then the catalog's recommended pick, then installed models, then fitting models
    (regular before experimental, in setup's family order), then tighter/slower/low-disk models.
    Hardware-incompatible families that setup omits (such as NVFP4 on AMD or Intel) are listed
    under `unavailable_models`. Every row says what it costs: the wizard's fit words and, for a
    model that is not on this computer yet, what a start would download. Without the installer
    files (setup.py beside this terminal) `available` is false with the reason, and the window
    keeps editing the preset it has."""
    from strata_cli.launch import catalog as C, store
    s = None
    if name:
        try:
            s = store.load(name, missing_ok=True)
        except Exception:                     # noqa: BLE001 - a damaged preset still gets a catalog
            s = None
    try:
        cat = C.Catalog()
        hw = cat.hardware()
        comp = cat.computer()
        rows = cat.rows(hw, own=(s.family, s.model) if (s and s.model_path) else None)
    except C.CatalogUnavailable as e:
        return {"available": False, "reason": str(e)}
    except Exception as e:                    # noqa: BLE001 - a catalog that cannot be read still says why
        return {"available": False, "reason": f"{type(e).__name__}: {e}"}
    current = None if (s and s.model_path) else ((s.family, s.model) if (s and s.family and s.model) else None)
    vendor = getattr(comp, "engine_vendor", None)
    picked: dict = {}
    extra_unavailable: list[dict] = []
    seen_unavail: set[str] = set()

    for idx, r in enumerate(rows):
        if vendor in ("amd", "intel") and r.family == "nvfp4" and not r.installed and current != (r.family, r.model):
            if r.family_title not in seen_unavail:
                seen_unavail.add(r.family_title)
                extra_unavailable.append({"title": r.family_title, "reason": "runs on NVIDIA cards only"})
            continue
        picked.setdefault((r.family, r.model), (idx, r))

    indexed: list[tuple[int, dict]] = [(idx, _row_dict(r, current)) for idx, r in picked.values()]
    if s and s.model_path:                    # the preset runs the person's own files, not a catalog model
        indexed.insert(0, (-1, {"family": s.family, "family_title": "Your own files", "model": None,
                                "title": Path(str(s.model_path)).name or "Your own model files",
                                "about": "", "installed": True, "recommended": False, "verdict": "", "words": "",
                                "sentence": "", "download_gb": 0.0, "memory_gb": 0.0, "fit_gb": 0.0,
                                "experimental": False, "images": False, "own": True, "current": True}))
    elif current and not any(row["current"] for _, row in indexed):
        indexed.insert(0, (-1, {"family": s.family, "family_title": str(s.family), "model": s.model,
                                "title": f"{s.model} ({s.family})", "about": "", "installed": False,
                                "recommended": False, "verdict": "", "words": "", "sentence": "",
                                "download_gb": None, "memory_gb": None, "fit_gb": None,
                                "experimental": False, "images": False, "own": False, "current": True}))
    indexed.sort(key=lambda pair: _model_sort_key(pair[1], pair[0]))
    out = [row for _, row in indexed]
    gpus = [{"name": g.get("name") or f"card {g.get('index')}", "index": g.get("index"),
             "vram_total_mib": int(round(float(g.get("vram_gb") or 0) * 1024))} for g in comp.usable_gpus]
    unavailable: list[dict] = []
    unavail_titles: set[str] = set()
    for t, w in cat.unavailable(hw):
        if t not in unavail_titles:
            unavail_titles.add(t)
            unavailable.append({"title": t, "reason": w})
    for u in extra_unavailable:
        if u["title"] not in unavail_titles:
            unavail_titles.add(u["title"])
            unavailable.append(u)
    return {"available": True, "computer": comp.line(), "rows": out, "gpus": gpus,
            "unavailable_models": unavailable[:6]}


def contexts(family: str | None, model: str | None = None) -> dict:
    """The context sizes to offer for a model, with their plain words and this PC's recommendation.

    Without the installer files the standard sizes are offered and `reason` says so."""
    from strata_cli.launch import catalog as C, settings as S
    sizes, rec, reason = None, None, None
    try:
        cat = C.Catalog()
        sizes = cat.contexts_for(family, model)
        try:
            rec = cat.recommendation().get("context")
        except Exception:                     # noqa: BLE001 - the sizes still show without a recommendation
            rec = None
    except C.CatalogUnavailable as e:
        reason = str(e)
    except Exception as e:                    # noqa: BLE001
        reason = f"{type(e).__name__}: {e}"
    if sizes is None:
        if not family:
            return {"available": False, "reason": "Choose a model to see the context sizes it was trained for.",
                    "sizes": [], "recommended": None}
        sizes, reason = list(S.FALLBACK_CONTEXTS), "the model list is not here; these are the standard sizes"
    out = [{"tokens": int(n), "label": S.context_label(int(n)), "words": S.words_for(int(n)),
            "recommended": bool(rec and int(n) == int(rec))} for n in sizes]
    return {"available": reason is None, "reason": reason, "sizes": out,
            "recommended": int(rec) if rec else None}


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
    """Open the setup guide itself (docs/AI_SETUP.md), so a new user lands on the words, not a folder."""
    docs = TERMINAL.parent / "docs"
    guide = docs / "AI_SETUP.md"
    target = guide if guide.is_file() else (docs if docs.exists() else TERMINAL.parent)
    _open(target)
    return {"ok": True, "opened": str(target)}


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
