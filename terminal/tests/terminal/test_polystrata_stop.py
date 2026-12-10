"""Unit tests for `polystrata.py stop` (`just stop`)."""
from __future__ import annotations

import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

TERMINAL_ROOT = Path(__file__).resolve().parents[2]
if str(TERMINAL_ROOT) not in sys.path:
    sys.path.insert(0, str(TERMINAL_ROOT))

import polystrata  # noqa: E402
from strata_control import procs, runtime  # noqa: E402


class TestPolystrataStopHelpers(unittest.TestCase):
    def test_is_server_cmd_matches_script_and_module_forms(self):
        self.assertTrue(polystrata._is_server_cmd(["python", "serve/server.py", "--port", "8080"]))
        self.assertTrue(polystrata._is_server_cmd(["python", r"C:\repo\terminal\serve\server.py"]))
        self.assertTrue(polystrata._is_server_cmd(["python", "server.py", "--engine", "strata"]))
        self.assertTrue(polystrata._is_server_cmd(["python", "-m", "serve.server", "--port", "8095"]))
        self.assertTrue(polystrata._is_server_cmd(["python", "-mserve.server"]))
        self.assertFalse(polystrata._is_server_cmd([]))
        self.assertFalse(polystrata._is_server_cmd(["python", "other/server.py"]))
        self.assertFalse(polystrata._is_server_cmd(["python", "-m", "http.server"]))

    def test_port_from_cmd_reads_flag_or_config(self):
        self.assertEqual(polystrata._port_from_cmd(["python", "serve/server.py", "--port", "8123"]), 8123)
        self.assertEqual(polystrata._port_from_cmd(["python", "serve/server.py", "--port=8124"]), 8124)
        self.assertEqual(polystrata._port_from_cmd(["python", "serve/server.py"]), 8080)
        self.assertIsNone(polystrata._port_from_cmd(["python", "other.py"]))

        with tempfile.TemporaryDirectory() as td:
            cfg = Path(td) / "strata-test.json"
            cfg.write_text(json.dumps({"port": 8222}), encoding="utf-8-sig")
            self.assertEqual(
                polystrata._port_from_cmd(["python", "serve/server.py", "--config", str(cfg)]),
                8222,
            )
            self.assertEqual(
                polystrata._port_from_cmd(["python", "serve/server.py", f"--config={cfg}"]),
                8222,
            )


class TestPolystrataStopCommand(unittest.TestCase):
    def _run_stop(self, argv: list[str], *, patches=()) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        base_patches = [
            mock.patch.object(runtime, "active_managed_instances", return_value=[]),
            mock.patch.object(procs, "records", return_value=[]),
            mock.patch.object(procs, "end_leftovers", return_value={"ended": [], "gone": [], "stuck": [], "unverifiable": []}),
            mock.patch.object(procs, "end_orphans", return_value=[]),
            mock.patch.object(polystrata, "_find_local_servers", return_value=[]),
            mock.patch.object(polystrata.registry, "discover", return_value=[]),
            mock.patch.object(polystrata.terminal, "api", return_value=(0, {})),
        ]
        with contextlib.ExitStack() as stack:
            for p in base_patches:
                stack.enter_context(p)
            for p in patches:
                stack.enter_context(p)
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                rc = polystrata.main(["stop", *argv])
        return rc, out.getvalue(), err.getvalue()

    def test_nothing_running_returns_zero(self):
        rc, out, err = self._run_stop([])
        self.assertEqual(rc, 0)
        self.assertIn("not running", out.lower())
        self.assertEqual(err, "")

    def test_stops_active_managed_runtimes(self):
        stop_mock = mock.MagicMock(return_value={"ok": True, "state": "stopped"})
        rc, out, err = self._run_stop(
            [],
            patches=[
                mock.patch.object(
                    runtime,
                    "active_managed_instances",
                    return_value=[{"profile": "launch-deck", "state": "ready"}],
                ),
                mock.patch.object(runtime, "stop", new=stop_mock),
            ],
        )
        self.assertEqual(rc, 0)
        self.assertIn("launch-deck", out)
        self.assertEqual(err, "")
        stop_mock.assert_called_once_with("launch-deck", timeout=120)

    def test_explicit_profile_positional_and_already_stopped(self):
        stop_mock = mock.MagicMock(return_value={"ok": True, "state": "stopped"})
        rc, out, err = self._run_stop(["default"], patches=[mock.patch.object(runtime, "stop", new=stop_mock)])
        self.assertEqual(rc, 0)
        self.assertIn("default", out)
        self.assertEqual(err, "")
        stop_mock.assert_called_once_with("default", timeout=120)

        err_stopped = runtime.ProfileError("runtime is not managed or is stopped", 3)
        rc2, out2, err2 = self._run_stop(
            ["--profile", "default"],
            patches=[mock.patch.object(runtime, "stop", side_effect=err_stopped)],
        )
        self.assertEqual(rc2, 0)
        self.assertIn("not running", out2.lower())
        self.assertEqual(err2, "")

    def test_stops_standalone_server_discovered_via_child_record_and_local_scan(self):
        engine_rec = {
            "pid": 2002,
            "token": "eng-tok",
            "cmd": ["strata.exe", "--serve"],
            "role": "engine",
            "profile": None,
            "parent": {"pid": 1001, "token": "srv-tok"},
        }
        local_srv = {
            "pid": 1002,
            "token": "srv-tok-2",
            "cmd": ["python", "serve/server.py", "--port", "8090"],
            "role": "server",
            "port": 8090,
        }

        def fake_is_same(pid, token, cmd):
            return (pid, token) == (2002, "eng-tok")

        def fake_api(base, path, body=None, key="", timeout=900):
            if base == "http://127.0.0.1:8080" and path == "/health":
                return (200, {"service": "strata", "loaded": True})
            if base == "http://127.0.0.1:8080" and path == "/unload":
                return (200, {"status": "unloaded"})
            return (0, {})

        end_one_mock = mock.MagicMock(return_value="ended")
        left_mock = mock.MagicMock(
            return_value={"ended": [{"pid": 3003, "role": "engine"}], "gone": [], "stuck": [], "unverifiable": []}
        )
        orphan_mock = mock.MagicMock(return_value=[{"pid": 4004, "outcome": "ended"}])
        rc, out, err = self._run_stop(
            [],
            patches=[
                mock.patch.object(procs, "records", return_value=[engine_rec]),
                mock.patch.object(procs, "is_same", side_effect=fake_is_same),
                mock.patch.object(procs, "start_token", return_value="srv-tok"),
                mock.patch.object(procs, "command_line", return_value=["python", "serve/server.py", "--port", "8080"]),
                mock.patch.object(polystrata, "_find_local_servers", return_value=[local_srv]),
                mock.patch.object(polystrata.registry, "discover", return_value=[{"id": "q2_0", "exe": "C:/bin/strata.exe", "config": "C:/x.json"}]),
                mock.patch.object(polystrata.terminal, "api", side_effect=fake_api),
                mock.patch.object(procs, "end_one", new=end_one_mock),
                mock.patch.object(procs, "end_leftovers", new=left_mock),
                mock.patch.object(procs, "end_orphans", new=orphan_mock),
            ],
        )
        self.assertEqual(rc, 0)
        self.assertEqual(err, "")
        ended_pids = [call.args[0]["pid"] for call in end_one_mock.call_args_list]
        self.assertIn(1001, ended_pids)
        self.assertIn(1002, ended_pids)
        self.assertIn(2002, ended_pids)
        left_mock.assert_called_once()
        orphan_mock.assert_called_once_with("C:/bin/strata.exe", grace=8.0, settle=15.0)
        self.assertIn("1001", out)
        self.assertIn("1002", out)
        self.assertIn("3003", out)
        self.assertIn("4004", out)

    def test_port_filter_stops_only_matching_runtime_and_server(self):
        def fake_status(name):
            return {"profile": name, "api_url": "http://127.0.0.1:8095" if name == "p1" else "http://127.0.0.1:8080"}

        srv_8080 = {"pid": 111, "token": "t1", "cmd": ["python", "serve/server.py", "--port", "8080"], "role": "server", "port": 8080}
        srv_8095 = {"pid": 222, "token": "t2", "cmd": ["python", "serve/server.py", "--port", "8095"], "role": "server", "port": 8095}

        stop_mock = mock.MagicMock(return_value={"ok": True, "state": "stopped"})
        end_one_mock = mock.MagicMock(return_value="ended")
        rc, out, err = self._run_stop(
            ["--port", "8095"],
            patches=[
                mock.patch.object(runtime, "active_managed_instances", return_value=[{"profile": "p1"}, {"profile": "p2"}]),
                mock.patch.object(runtime, "status", side_effect=fake_status),
                mock.patch.object(procs, "records", return_value=[srv_8080, srv_8095]),
                mock.patch.object(procs, "is_same", return_value=True),
                mock.patch.object(runtime, "stop", new=stop_mock),
                mock.patch.object(procs, "end_one", new=end_one_mock),
            ],
        )
        self.assertEqual(rc, 0)
        self.assertEqual(err, "")
        stop_mock.assert_called_once_with("p1", timeout=120)
        end_one_mock.assert_called_once()
        self.assertEqual(end_one_mock.call_args.args[0]["pid"], 222)
        self.assertIn("8095", out)

    def test_http_unload_fallback_cases(self):
        # Loaded -> 200 unloaded
        def api_unload_ok(base, path, body=None, key="", timeout=900):
            if base == "http://127.0.0.1:8080" and path == "/health":
                return (200, {"service": "strata", "loaded": True})
            if base == "http://127.0.0.1:8080" and path == "/unload":
                return (200, {"status": "unloaded"})
            return (0, {})

        rc, out, err = self._run_stop(["--port", "8080"], patches=[mock.patch.object(polystrata.terminal, "api", side_effect=api_unload_ok)])
        self.assertEqual(rc, 0)
        self.assertIn("unloaded", out)
        self.assertEqual(err, "")

        # Already unloaded -> 0
        rc2, out2, err2 = self._run_stop(
            ["--port", "8080"],
            patches=[mock.patch.object(polystrata.terminal, "api", return_value=(200, {"service": "strata", "loaded": False}))],
        )
        self.assertEqual(rc2, 0)
        self.assertIn("already unloaded", out2)
        self.assertEqual(err2, "")

        # Busy (409) -> 1
        def api_busy(base, path, body=None, key="", timeout=900):
            if path == "/health":
                return (200, {"service": "strata", "loaded": True})
            return (409, {"status": "busy"})

        rc3, _out3, err3 = self._run_stop(["--port", "8080"], patches=[mock.patch.object(polystrata.terminal, "api", side_effect=api_busy)])
        self.assertEqual(rc3, 1)
        self.assertIn("busy", err3)

        # Auth required (401) -> 1
        def api_auth(base, path, body=None, key="", timeout=900):
            if path == "/health":
                return (200, {"service": "strata", "loaded": True})
            return (401, {"error": {"message": "unauthorized"}})

        rc4, _out4, err4 = self._run_stop(["--port", "8080"], patches=[mock.patch.object(polystrata.terminal, "api", side_effect=api_auth)])
        self.assertEqual(rc4, 1)
        self.assertIn("API key", err4)

    def test_error_propagation_on_runtime_failure_or_stuck_process(self):
        with mock.patch.object(runtime, "stop", return_value={"ok": False, "error": "drain_failed"}):
            rc, _out, err = self._run_stop(
                [],
                patches=[mock.patch.object(runtime, "active_managed_instances", return_value=[{"profile": "deck"}])],
            )
        self.assertEqual(rc, 1)
        self.assertIn("drain_failed", err)

        srv = {"pid": 999, "token": "tok", "cmd": ["python", "serve/server.py", "--port", "8080"], "role": "server"}
        with mock.patch.object(procs, "end_one", return_value="stuck"):
            rc2, _out2, err2 = self._run_stop(
                [],
                patches=[
                    mock.patch.object(procs, "records", return_value=[srv]),
                    mock.patch.object(procs, "is_same", return_value=True),
                ],
            )
        self.assertEqual(rc2, 1)
        self.assertIn("999", err2)


if __name__ == "__main__":
    unittest.main()
