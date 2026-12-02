"""The engine cockpit's bridge: presets, the staged start, status, the log tail and the
server probe, with no engine, no graphics card and no downloads (the start and the plan
are fakes; the server probe talks to a throwaway local HTTP server)."""

from __future__ import annotations

import json
import os
import re
import threading
import time
import unittest
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

from gui import bridge
from strata_cli.launch import catalog as _catmod
from strata_cli.launch import runner, store
from strata_cli.launch.settings import LaunchSettings


class TempPresets(unittest.TestCase):
    """Every test works in its own preset and runtime folders."""

    def setUp(self):
        self._tmp = __import__("tempfile").mkdtemp(prefix="gui-bridge-")
        presets = Path(self._tmp) / "presets"
        runtime = Path(self._tmp) / "runtime"
        presets.mkdir(); runtime.mkdir()
        self._old = {k: os.environ.get(k) for k in ("STRATA_LAUNCH_PRESET_DIR", "STRATA_RUNTIME_DIR")}
        os.environ["STRATA_LAUNCH_PRESET_DIR"] = str(presets)
        os.environ["STRATA_RUNTIME_DIR"] = str(runtime)
        bridge._RUNS.clear()

    def tearDown(self):
        bridge._RUNS.clear()
        for k, v in self._old.items():
            if v is None: os.environ.pop(k, None)
            else: os.environ[k] = v

    def preset(self, name="deck", **kw) -> LaunchSettings:
        kw.setdefault("model", "IQ4_XS")
        kw.setdefault("family", "qwen")
        kw.setdefault("context", 4096)
        s = LaunchSettings(name=name, **kw)
        store.save(s, name)
        return s


class PresetsTest(TempPresets):
    def test_presets_lists_names_and_state(self):
        self.preset()
        rows = bridge.presets()
        self.assertEqual([r["name"] for r in rows], ["deck"])
        self.assertEqual(rows[0]["state"], "stopped")          # runtime.status: no state file yet
        self.assertEqual(rows[0]["model"], "IQ4_XS")

    def test_save_roundtrip_and_key_privacy(self):
        self.preset()
        out = bridge.save_preset("deck", {"context": 8192, "api_key": "s3cret", "kv": "int8", "bogus": 1})
        self.assertTrue(out["ok"])
        again = bridge.read_preset("deck")
        self.assertEqual(again["context"], 8192)
        self.assertEqual(again["kv"], "int8")
        self.assertNotIn("bogus", again)                        # unknown fields are dropped, as the wizard's save does
        self.assertEqual(again["api_key"], "set")               # the key is never returned whole
        on_disk = json.loads((store.preset_dir() / "deck.json").read_text(encoding="utf-8-sig"))
        self.assertEqual(on_disk["api_key"], "s3cret")          # it is stored, privately, for the launch

    def test_save_creates_a_new_preset(self):
        bridge.save_preset("fresh", {"model": "IQ3_XXS"})
        self.assertEqual([r["name"] for r in bridge.presets()], ["fresh"])


def _fake_runner(events: list, gate: threading.Event, hold: threading.Event, fail: bool):
    """A Runner stand-in: emits staged events, waits on `hold`, then answers."""

    class FakeRunner:
        def __init__(self, s, *, assume_yes=False, emit=None, cancel=None):
            self._emit = emit

        def run(self, *, start=True):
            for stage, text in (("engine", "Looking for the engine…"), ("model", "Loading the model…")):
                if self._emit: self._emit(runner.Event(stage, text, 10.0, "info", {}))
            gate.set()
            hold.wait(10)
            if fail:
                raise runner.LaunchError("The model could not be installed.", "Run it again.", 6)
            return runner.Result(profile="deck", urls=["http://127.0.0.1:8095"], key=None, tune_word=None,
                                 notices=[], config="x", serving=True)
    return FakeRunner


class StartTest(TempPresets):
    def test_start_reports_staged_progress_then_ready(self):
        self.preset()
        gate, hold = threading.Event(), threading.Event()
        with mock.patch.object(runner, "Runner", _fake_runner([], gate, hold, fail=False)):
            out = bridge.start("deck")
            self.assertTrue(out["ok"])
            self.assertTrue(gate.wait(5), "the fake start never began")
            st = bridge.status("deck")
            self.assertEqual(st["state"], "starting")
            self.assertTrue(st["events"], "the staged events did not reach the status")
            self.assertEqual(st["events"][0]["stage"], "engine")
            hold.set()
            for _ in range(100):
                if bridge._RUNS["deck"].state != "starting": break
                time.sleep(0.05)
            self.assertEqual(bridge._RUNS["deck"].state, "ready")
            # the runtime's own answer stays the authority for the window; the run's events are kept
            self.assertEqual(bridge.status("deck")["state"], "stopped")
            self.assertTrue(bridge.status("deck")["last_events"])

    def test_a_failed_start_says_why_and_what_next(self):
        self.preset()
        gate, hold = threading.Event(), threading.Event()
        with mock.patch.object(runner, "Runner", _fake_runner([], gate, hold, fail=True)):
            bridge.start("deck")
            self.assertTrue(gate.wait(5))
            hold.set()
            for _ in range(100):
                if bridge.status("deck")["state"] == "failed": break
                time.sleep(0.05)
            st = bridge.status("deck")
            self.assertEqual(st["state"], "failed")
            self.assertEqual(st["error"], "The model could not be installed.")
            self.assertEqual(st["next"], "Run it again.")

    def test_a_second_start_while_one_runs_is_refused(self):
        self.preset()
        gate, hold = threading.Event(), threading.Event()
        with mock.patch.object(runner, "Runner", _fake_runner([], gate, hold, fail=False)):
            self.assertTrue(bridge.start("deck")["ok"])
            self.assertTrue(gate.wait(5))
            second = bridge.start("deck")
            self.assertFalse(second["ok"])
            hold.set()

    def test_stop_cancels_the_session_start(self):
        self.preset()
        gate, hold = threading.Event(), threading.Event()
        with mock.patch.object(runner, "Runner", _fake_runner([], gate, hold, fail=False)), \
                mock.patch("strata_control.runtime.stop", return_value={"ok": True}) as stop:
            bridge.start("deck")
            self.assertTrue(gate.wait(5))
            bridge.stop("deck")
            stop.assert_called_once()
            hold.set()


class TailTest(TempPresets):
    def test_tail_reads_the_log_the_engine_wrote(self):
        log = Path(self._tmp) / "deck.server.log"
        log.write_text("first\n\n[14:37] serving on 127.0.0.1:8095\n", encoding="utf-8")
        with mock.patch.object(bridge, "_log_paths", return_value=[log]):
            self.assertEqual(bridge.tail("deck", 2), ["first", "[14:37] serving on 127.0.0.1:8095"])
            self.assertEqual(len(bridge.tail("deck", 10)), 2)   # blank lines are dropped


class ServerDataTest(TempPresets):
    def test_a_server_that_answers_is_serving_with_its_data(self):
        seen = {}

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                seen["auth"] = self.headers.get("Authorization")
                if self.path == "/api/requests":
                    body = json.dumps({"requests": [{"id": "r1", "path": "/v1/chat/completions", "state": "done",
                                                     "started_at": time.time(), "wallclock_s": 1.2}]})
                else:
                    body = json.dumps({"model": "GLM 5.3 Flash", "loaded": True})
                body = body.encode()
                self.send_response(200); self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body))); self.end_headers()
                self.wfile.write(body)

            def log_message(self, *a): pass

        httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        try:
            self.preset(port=httpd.server_address[1], api_key="k")
            out = bridge.server_data("deck")
            self.assertEqual(out["state"], "serving")
            self.assertEqual(out["status"]["model"], "GLM 5.3 Flash")
            self.assertEqual(out["requests"]["requests"][0]["path"], "/v1/chat/completions")
            self.assertEqual(seen["auth"], "Bearer k")          # the key is used, and never returned
            self.assertNotIn("api_key", json.dumps(out))
        finally:
            httpd.shutdown(); httpd.server_close()

    def test_no_server_says_unreachable(self):
        self.preset(port=1)                                     # nothing listens there
        out = bridge.server_data("deck")
        self.assertEqual(out["state"], "unreachable")


class PlanTest(TempPresets):
    def test_a_plan_that_cannot_be_built_says_why(self):
        self.preset()
        with mock.patch.object(runner, "Runner", side_effect=OSError("no catalog here")):
            out = bridge.plan("deck")
        self.assertIn("blocked", out)
        self.assertIn("no catalog", out["blocked"]["text"])


def _fake_plan_runner(captured):
    """A Runner stand-in for the plan: records the settings it was given, plans without running."""

    class FakeRunner:
        def __init__(self, s, *, assume_yes=False, emit=None, cancel=None):
            captured.append(s)

        def plan(self):
            return {"profile": "x", "warnings": []}

        def run(self, *, start=True):
            return None
    return FakeRunner


class PlanChoicesTest(TempPresets):
    def test_a_draft_plans_the_patch_on_top_of_the_preset(self):
        self.preset()
        captured = []
        with mock.patch.object(runner, "Runner", _fake_plan_runner(captured)):
            bridge.plan_choices("deck", {"context": 16384})
        s = captured[0]
        self.assertEqual(s.name, "deck")
        self.assertEqual(s.context, 16384)
        self.assertEqual(s.model, "IQ4_XS")               # the preset's own choices stay

    def test_a_catalog_pick_clears_the_own_files_path(self):
        self.preset(model_path="C:/models/my big.gguf")
        captured = []
        with mock.patch.object(runner, "Runner", _fake_plan_runner(captured)):
            bridge.plan_choices("deck", {"family": "qwen", "model": "IQ4_XS", "model_path": None})
        self.assertIsNone(captured[0].model_path)

    def test_a_draft_without_a_preset_starts_from_the_defaults(self):
        captured = []
        with mock.patch.object(runner, "Runner", _fake_plan_runner(captured)):
            bridge.plan_choices(None, {"family": "glm", "model": "Flash"})
        s = captured[0]
        self.assertEqual(s.family, "glm")
        self.assertIsNone(s.context)
        self.assertEqual(s.name, "draft")

    def test_a_damaged_preset_still_plans_from_the_defaults(self):
        (store.preset_dir() / "deck.json").write_text("{not json", encoding="utf-8")
        captured = []
        with mock.patch.object(runner, "Runner", _fake_plan_runner(captured)):
            bridge.plan_choices("deck", {"context": 8192})
        self.assertEqual(captured[0].context, 8192)

    def test_a_plan_that_would_download_does_not_start_the_download(self):
        """The wizard fetches nothing before a confirmed start; neither does the plan."""
        self.preset()
        calls = []

        class FakeRunner:
            def __init__(self, s, *, assume_yes=False, emit=None, cancel=None):
                self.emit = emit

            def plan(self):
                return {"profile": "x", "download": {"gb": 84.0, "text": "About 84 GB to download: the model."}, "warnings": []}

            def run(self, *, start=True):
                calls.append(start)
                return None

        with mock.patch.object(runner, "Runner", FakeRunner):
            out = bridge.plan_choices("deck", {"family": "qwen", "model": "IQ3_S"})
        self.assertEqual(calls, [])
        self.assertNotIn("blocked", out)
        self.assertTrue(any("84 GB" in e["text"] for e in out["events"]))

    def test_the_plan_gives_up_instead_of_stranding_the_window(self):
        self.preset()

        class FakeRunner:
            def __init__(self, s, *, assume_yes=False, emit=None, cancel=None):
                self.cancel = cancel

            def plan(self):
                return {"profile": "x", "download": {"gb": 0.0, "text": ""}, "warnings": []}

            def run(self, *, start=True):
                for _ in range(300):
                    if self.cancel is not None and self.cancel.wait(0.1):
                        return None
                return None

        with mock.patch.object(runner, "Runner", FakeRunner), \
                mock.patch.object(bridge, "_PLAN_RUN_TIMEOUT_S", 0.4):
            out = bridge.plan("deck")
        self.assertIn("taking too long", out["blocked"]["text"])


class _StubCatalog:
    """The catalog's shape without the installer files: two models, one installed, one recommended."""

    def __init__(self):
        R = _catmod.ModelRow
        self._rows = [
            R(family="qwen", family_title="Qwen3.8-Flash-Next", model="IQ4_XS", id="qweniq4xs", about="",
              download_gb=23.0, need_vram_gb=5.0, need_ram_gb=18.0, spill_gb=0.0, verdict="fits",
              words="fits", experimental=False, images=False, installed=True),
            R(family="qwen", family_title="Qwen3.8-Flash-Next", model="IQ3_XXS", id="qweniq3xxs", about="",
              download_gb=14.0, need_vram_gb=4.0, need_ram_gb=10.0, spill_gb=0.0, verdict="slower",
              words="may run slower", experimental=False, images=False, installed=False, recommended=True),
        ]

    def hardware(self):
        return {"ram_gb": 64.0, "gpus": [{"name": "RTX", "vram_gb": 12.0, "index": 0}], "os": "Windows"}

    def rows(self, hw=None, own=None):
        return list(self._rows)

    def computer(self):
        class _C:
            def line(self):
                return "RTX 12 GB \u00b7 64 GB RAM"
            @property
            def usable_gpus(self):
                return [{"name": "RTX", "index": 0, "vram_gb": 12.0}]
        return _C()

    def contexts_for(self, family, model=None):
        return [8192, 32768, 65536]

    def recommendation(self):
        return {"family": "qwen", "model": "IQ3_XXS", "context": 32768}

    def unavailable(self, hw=None):
        return [("Big Model", "the installed engine does not run it")]


class _BrokenCatalog:
    def __init__(self):
        raise _catmod.CatalogUnavailable("This Terminal does not carry the model list.")


class CatalogTest(TempPresets):
    def test_the_preset_first_then_installed_then_the_recommended_pick(self):
        self.preset(model="IQ4_XS")
        with mock.patch.object(_catmod, "Catalog", _StubCatalog):
            out = bridge.catalog("deck")
        self.assertTrue(out["available"])
        self.assertEqual(out["computer"], "RTX 12 GB \u00b7 64 GB RAM")
        self.assertEqual(out["gpus"], [{"name": "RTX", "index": 0, "vram_total_mib": 12288}])
        titles = [r["title"] for r in out["rows"]]
        self.assertEqual(titles[0], "Qwen3.8-Flash-Next IQ4_XS")       # the preset's model, first
        self.assertTrue(out["rows"][0]["current"] and out["rows"][0]["installed"])
        self.assertIn("Qwen3.8-Flash-Next IQ3_XXS", titles)            # the recommended pick is offered
        rec = next(r for r in out["rows"] if r["recommended"])
        self.assertFalse(rec["installed"])
        self.assertEqual(rec["download_gb"], 14.0)
        self.assertEqual(rec["words"], "may run slower")
        self.assertEqual(out["unavailable_models"][0]["title"], "Big Model")

    def test_a_preset_on_its_own_files_gets_an_own_row_first(self):
        self.preset(model_path="C:/models/my big.gguf")
        with mock.patch.object(_catmod, "Catalog", _StubCatalog):
            out = bridge.catalog("deck")
        first = out["rows"][0]
        self.assertTrue(first["own"] and first["current"])
        self.assertEqual(first["title"], "my big.gguf")

    def test_a_preset_model_that_is_neither_installed_nor_recommended_is_kept(self):
        self.preset(model="IQ1_M")
        with mock.patch.object(_catmod, "Catalog", _StubCatalog):
            out = bridge.catalog("deck")
        first = out["rows"][0]
        self.assertTrue(first["current"])
        self.assertEqual(first["title"], "IQ1_M (qwen)")

    def test_a_missing_catalog_says_why(self):
        self.preset()
        with mock.patch.object(_catmod, "Catalog", _BrokenCatalog):
            out = bridge.catalog("deck")
        self.assertFalse(out["available"])
        self.assertIn("model list", out["reason"])

    def test_all_catalog_models_returned_in_recommended_order(self):
        R = _catmod.ModelRow

        class _RichCatalog(_StubCatalog):
            def __init__(self):
                self._rows = [
                    # Intentionally out of order & with alphabetically-early experimental titles
                    R(family="glm", family_title="GLM 5.3 Flash", model="Aaa-No", id="glmno", about="too big",
                      download_gb=110.0, need_vram_gb=12.0, need_ram_gb=96.0, spill_gb=0.0, verdict="no",
                      words="too big", experimental=True, images=False, installed=False),
                    R(family="gemma4", family_title="Gemma 4", model="Aaa-Exp-Fit", id="gemmafit", about="exp fit",
                      download_gb=13.0, need_vram_gb=5.0, need_ram_gb=11.0, spill_gb=0.0, verdict="fits",
                      words="fits", experimental=True, images=True, installed=False),
                    R(family="unsloth", family_title="Qwen3.8-Flash-Next (Unsloth)", model="UD-Q4", id="u4", about="slower",
                      download_gb=111.0, need_vram_gb=8.0, need_ram_gb=78.0, spill_gb=0.0, verdict="slower",
                      words="may run slower", experimental=False, images=True, installed=False),
                    R(family="qwen", family_title="Qwen3.8-Flash-Next", model="Q2_0", id="q20", about="2-bit, fastest",
                      download_gb=66.4, need_vram_gb=5.0, need_ram_gb=35.0, spill_gb=0.0, verdict="fits",
                      words="fits", experimental=False, images=True, installed=False, fit_gb=37.6),
                    R(family="swift", family_title="Swift 1.5", model="IQ2_XS", id="siq2", about="short thinker",
                      download_gb=68.0, need_vram_gb=5.0, need_ram_gb=36.5, spill_gb=0.0, verdict="tight",
                      words="tight: close other programs", experimental=False, images=True, installed=False),
                    R(family="coder", family_title="Qwen3.8-Flash-Next Coder", model="IQ1_M", id="ciq1", about="coding",
                      download_gb=58.4, need_vram_gb=5.0, need_ram_gb=24.4, spill_gb=0.0, verdict="fits",
                      words="fits", experimental=False, images=True, installed=True),
                    R(family="qwen", family_title="Qwen3.8-Flash-Next", model="IQ3_XXS", id="qiq3xxs", about="recommended",
                      download_gb=75.8, need_vram_gb=5.0, need_ram_gb=43.9, spill_gb=0.0, verdict="fits",
                      words="fits", experimental=False, images=True, installed=False, recommended=True),
                    R(family="lfm25", family_title="LFM2.5", model="UD-Q3", id="lfmdisk", about="disk short",
                      download_gb=10.9, need_vram_gb=4.0, need_ram_gb=12.0, spill_gb=0.0, verdict="disk",
                      words="not enough disk space", experimental=True, images=False, installed=False),
                    R(family="qwen", family_title="Qwen3.8-Flash-Next", model="IQ3_S", id="qiq3s", about="current",
                      download_gb=83.6, need_vram_gb=5.0, need_ram_gb=51.3, spill_gb=0.0, verdict="slower",
                      words="may run slower", experimental=False, images=True, installed=False),
                ]

        self.preset(family="qwen", model="IQ3_S")
        with mock.patch.object(_catmod, "Catalog", _RichCatalog):
            out = bridge.catalog("deck")
        self.assertEqual(len(out["rows"]), 9)
        self.assertEqual(
            [(r["family"], r["model"]) for r in out["rows"]],
            [
                ("qwen", "IQ3_S"),        # 1. current preset
                ("qwen", "IQ3_XXS"),      # 2. recommended pick
                ("coder", "IQ1_M"),       # 3. installed
                ("qwen", "Q2_0"),         # 4. fits (regular, in setup order)
                ("gemma4", "Aaa-Exp-Fit"),# 5. fits (experimental)
                ("swift", "IQ2_XS"),      # 6. tight
                ("unsloth", "UD-Q4"),     # 7. slower
                ("lfm25", "UD-Q3"),       # 8. disk
                ("glm", "Aaa-No"),        # 9. no
            ],
        )

    def test_recommended_comes_before_other_installed_models_when_no_current_preset(self):
        with mock.patch.object(_catmod, "Catalog", _StubCatalog):
            out = bridge.catalog(None)
        self.assertEqual(
            [(r["family"], r["model"]) for r in out["rows"]],
            [("qwen", "IQ3_XXS"), ("qwen", "IQ4_XS")],
        )

    def test_nvfp4_omitted_on_amd_and_intel_and_kept_on_nvidia(self):
        R = _catmod.ModelRow

        def make_catalog(vendor: str, *, nvfp4_installed: bool = False):
            class _VendorCatalog(_StubCatalog):
                def __init__(self):
                    self._rows = [
                        R(family="qwen", family_title="Qwen3.8-Flash-Next", model="IQ3_S", id="qiq3s", about="",
                          download_gb=83.6, need_vram_gb=5.0, need_ram_gb=51.3, spill_gb=0.0, verdict="fits",
                          words="fits", experimental=False, images=True, installed=False, recommended=True),
                        R(family="nvfp4", family_title="Qwen3.8-Flash-Next (NVFP4)", model="NVFP4", id="nv1", about="",
                          download_gb=128.0, need_vram_gb=8.0, need_ram_gb=69.0, spill_gb=0.0, verdict="fits",
                          words="fits", experimental=False, images=True, installed=nvfp4_installed),
                        R(family="nvfp4", family_title="Qwen3.8-Flash-Next (NVFP4)", model="NVFP4-QAD", id="nv2", about="",
                          download_gb=102.2, need_vram_gb=8.0, need_ram_gb=69.0, spill_gb=0.0, verdict="fits",
                          words="fits", experimental=False, images=True, installed=False),
                    ]

                def computer(self):
                    c = super().computer()
                    c.engine_vendor = vendor
                    return c

            return _VendorCatalog

        for v in ("amd", "intel"):
            with mock.patch.object(_catmod, "Catalog", make_catalog(v)):
                out = bridge.catalog(None)
            self.assertEqual([r["family"] for r in out["rows"]], ["qwen"])
            self.assertIn(
                {"title": "Qwen3.8-Flash-Next (NVFP4)", "reason": "runs on NVIDIA cards only"},
                out["unavailable_models"],
            )

        with mock.patch.object(_catmod, "Catalog", make_catalog("nvidia")):
            out_nv = bridge.catalog(None)
        self.assertEqual([r["family"] for r in out_nv["rows"]], ["qwen", "nvfp4", "nvfp4"])

        # Already-installed nvfp4 on an AMD preset stays selectable
        with mock.patch.object(_catmod, "Catalog", make_catalog("amd", nvfp4_installed=True)):
            out_inst = bridge.catalog(None)
        self.assertEqual([(r["family"], r["model"]) for r in out_inst["rows"]], [("qwen", "IQ3_S"), ("nvfp4", "NVFP4")])

    def test_row_includes_about_and_fit_gb(self):
        R = _catmod.ModelRow

        class _FieldsCatalog(_StubCatalog):
            def __init__(self):
                self._rows = [
                    R(family="qwen", family_title="Qwen3.8-Flash-Next", model="Q2_0", id="q20",
                      about="2-bit, the fastest", download_gb=66.4, need_vram_gb=5.0, need_ram_gb=35.0,
                      spill_gb=0.0, verdict="fits", words="fits", experimental=False, images=True,
                      installed=False, recommended=True, memory_gb=35.0, fit_gb=37.6),
                ]

        with mock.patch.object(_catmod, "Catalog", _FieldsCatalog):
            out = bridge.catalog(None)
        row = out["rows"][0]
        self.assertEqual(row["about"], "2-bit, the fastest")
        self.assertEqual(row["fit_gb"], 37.6)

        self.preset(model_path="C:/models/my big.gguf")
        with mock.patch.object(_catmod, "Catalog", _FieldsCatalog):
            own_out = bridge.catalog("deck")
        self.assertIn("about", own_out["rows"][0])
        self.assertIn("fit_gb", own_out["rows"][0])


class ContextsTest(TempPresets):
    def test_sizes_come_with_labels_words_and_the_recommendation(self):
        with mock.patch.object(_catmod, "Catalog", _StubCatalog):
            out = bridge.contexts("qwen", "IQ4_XS")
        self.assertTrue(out["available"])
        self.assertEqual([s["label"] for s in out["sizes"]], ["8K", "32K", "64K"])
        self.assertEqual(out["recommended"], 32768)
        self.assertTrue(next(s for s in out["sizes"] if s["tokens"] == 32768)["recommended"])
        self.assertIn("words", out["sizes"][0]["words"])

    def test_without_a_model_the_standard_sizes_still_show(self):
        with mock.patch.object(_catmod, "Catalog", _StubCatalog):
            out = bridge.contexts(None)
        self.assertTrue(out["available"])
        self.assertEqual(len(out["sizes"]), 3)

    def test_without_the_installer_files_the_standard_sizes_are_offered(self):
        with mock.patch.object(_catmod, "Catalog", _BrokenCatalog):
            out = bridge.contexts("qwen", "IQ4_XS")
        self.assertFalse(out["available"])
        self.assertIn("standard sizes", out["reason"])
        from strata_cli.launch import settings as S
        self.assertEqual([s["tokens"] for s in out["sizes"]], list(S.FALLBACK_CONTEXTS))

    def test_no_model_and_no_catalog_says_choose_a_model(self):
        with mock.patch.object(_catmod, "Catalog", _BrokenCatalog):
            out = bridge.contexts(None)
        self.assertFalse(out["available"])
        self.assertIn("Choose a model", out["reason"])
        self.assertEqual(out["sizes"], [])


class PresetActionsTest(TempPresets):
    def test_rename_moves_the_choices_and_the_key(self):
        self.preset(api_key="s3cret")
        self.assertTrue(bridge.presets_rename("deck", "renamed")["ok"])
        self.assertEqual({p.name for p in store.list_presets()}, {"renamed"})
        again = bridge.read_preset("renamed")
        self.assertEqual(again["api_key"], "set")             # the key comes along, still never shown
        self.assertEqual(again["context"], 4096)
        on_disk = json.loads((store.preset_dir() / "renamed.json").read_text(encoding="utf-8-sig"))
        self.assertEqual(on_disk["api_key"], "s3cret")

    def test_rename_to_the_same_name_changes_nothing(self):
        self.preset()
        self.assertTrue(bridge.presets_rename("deck", "deck")["ok"])
        self.assertEqual({p.name for p in store.list_presets()}, {"deck"})

    def test_rename_refuses_an_existing_name(self):
        self.preset(); self.preset("other")
        out = bridge.presets_rename("deck", "other")
        self.assertFalse(out["ok"])
        self.assertIn("already exists", out["error"])
        self.assertEqual({p.name for p in store.list_presets()}, {"deck", "other"})

    def test_rename_needs_a_name(self):
        self.preset()
        out = bridge.presets_rename("deck", "   ")
        self.assertFalse(out["ok"])
        self.assertIn("name", out["error"])

    def test_copy_carries_the_choices_and_the_key(self):
        self.preset(api_key="s3cret", context=8192)
        self.assertTrue(bridge.presets_copy("deck", "twin")["ok"])
        twin = bridge.read_preset("twin")
        self.assertEqual(twin["context"], 8192)
        self.assertEqual(twin["api_key"], "set")

    def test_copy_refuses_an_existing_name(self):
        self.preset(); self.preset("twin")
        out = bridge.presets_copy("deck", "twin")
        self.assertFalse(out["ok"])
        self.assertIn("already exists", out["error"])

    def test_delete_removes_only_that_preset(self):
        self.preset(); self.preset("other")
        self.assertTrue(bridge.presets_delete("deck")["ok"])
        self.assertEqual({p.name for p in store.list_presets()}, {"other"})
        out = bridge.presets_delete("deck")
        self.assertFalse(out["ok"])
        self.assertIn("no saved preset", out["error"])

    def test_save_can_remove_the_key(self):
        self.preset()
        bridge.save_preset("deck", {"api_key": "s3cret"})
        bridge.save_preset("deck", {"api_key": None})
        self.assertIsNone(bridge.read_preset("deck")["api_key"])
        on_disk = json.loads((store.preset_dir() / "deck.json").read_text(encoding="utf-8-sig"))
        self.assertIsNone(on_disk["api_key"])


class WebTest(unittest.TestCase):
    """The window's own files: the choices it offers are the settings', and every bridge call exists."""

    @classmethod
    def setUpClass(cls):
        root = Path(bridge.__file__).resolve().parent / "web"
        cls.html = (root / "index.html").read_text(encoding="utf-8")
        cls.js = (root / "gui.js").read_text(encoding="utf-8")

    def test_the_kv_options_are_the_settings_modes(self):
        from strata_cli.launch import settings as S
        block = re.search(r'<select class="st-input" id="cfg-kv">(.*?)</select>', self.html, re.S).group(1)
        values = re.findall(r'<option value="([^"]*)"', block)
        self.assertEqual(tuple(values), ("",) + S.KV_MODES)

    def test_every_bridge_call_the_window_makes_exists(self):
        names = sorted(set(re.findall(r'call\("([a-z_]+)"', self.js)))
        missing = [n for n in names if not callable(getattr(bridge, n, None))]
        self.assertEqual(missing, [])

    def test_the_status_line_announces_state_changes(self):
        self.assertIn('id="gx-status-line" class="gx-status" role="status"', self.html)

    def test_no_native_dialog_and_no_ghost_kv_mode(self):
        self.assertNotIn("window.confirm", self.js)
        self.assertNotIn('value="fp8"', self.html)

    def test_the_chooser_the_strip_and_the_ask_are_there(self):
        for mark in ('id="cfg-models"', 'id="cfg-models-bar"', 'id="cfg-model-search"',
                     'id="cfg-model-filters"', 'id="cfg-models-count"',
                     'id="cfg-contexts"', 'id="cfg-strip"', 'id="cfg-start"',
                     'id="cfg-menu"', 'id="ask"', 'id="cfg-key-remove"'):
            self.assertIn(mark, self.html)


if __name__ == "__main__":
    unittest.main()
