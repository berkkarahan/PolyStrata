"""The engine cockpit's bridge: presets, the staged start, status, the log tail and the
server probe, with no engine, no graphics card and no downloads (the start and the plan
are fakes; the server probe talks to a throwaway local HTTP server)."""

from __future__ import annotations

import json
import os
import threading
import time
import unittest
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

from gui import bridge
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
        s = LaunchSettings(name=name, model="IQ4_XS", family="qwen", context=4096, **kw)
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


if __name__ == "__main__":
    unittest.main()
