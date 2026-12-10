#!/usr/bin/env python3
"""PolyStrata from a terminal: which models are installed, starting the server, a chat, and a benchmark.

    python polystrata.py --list-models
    python polystrata.py start <name>                 start the server for that model in this terminal
    python polystrata.py stop                         stop a running PolyStrata engine and server
    python polystrata.py --model <name>                chat with it; /model in the chat changes it
    python polystrata.py benchmark --model <name>      speeds, memory and cache figures, as a table and as JSON

A model is one that setup installed (its run config, configs/strata-<name>.json or legacy strata-<name>.json,
is under this folder). One model is in memory at a time. With a server already running on the port, --model
switches that server to the model; without one, a server is started here and stopped when the chat or the benchmark ends.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import threading
import time
import urllib.error
from pathlib import Path

ROOT = Path(__file__).resolve().parent               # terminal/: the run configs, serve/ and tools/
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))            # chat.py
import chat as terminal  # noqa: E402
from serve import models as registry  # noqa: E402

SHORT = "Explain in three sentences why the sky is blue."
DOC = ("docs/GLM.md", "README.md")   # the long prompt is a question about this repository's own text


class Server:
    """The server a command talks to: the one running on the port, or one started here for the model."""

    def __init__(self, entry: dict, port: int, key: str, quiet: bool = False):
        self.base, self.key, self.child = f"http://127.0.0.1:{port}", key, None
        code, health = terminal.api(self.base, "/health", None, key, timeout=5)
        if code == 200 and health.get("service") == "strata":
            code, out = terminal.api(self.base, "/api/models/load", {"model": entry["id"]}, key)
            if code != 200:
                raise SystemExit(f"polystrata: {out.get('error', {}).get('message', 'the server did not load the model')}")
            return
        if code:
            raise SystemExit(f"polystrata: port {port} answers, but not as PolyStrata; use --port")
        print(f"starting {entry['id']} on port {port} (a first start takes a minute or two) ...", flush=True)
        out = subprocess.DEVNULL if quiet else None
        self.child = subprocess.Popen([sys.executable, str(ROOT / "serve" / "server.py"), "--engine", "strata",
                                       "--config", entry["config"], "--port", str(port)], stdout=out, cwd=str(ROOT))
        while True:
            if self.child.poll() is not None:
                raise SystemExit(f"polystrata: the server ended before it was ready (exit code {self.child.returncode})")
            code, health = terminal.api(self.base, "/health", None, key, timeout=5)
            if code == 200 and health.get("loaded"):
                return
            time.sleep(1)

    def close(self):
        if self.child is not None and self.child.poll() is None:
            self.child.terminate()               # the server ends its engine on the way out
            try:
                self.child.wait(timeout=90)
            except subprocess.TimeoutExpired:
                self.child.kill()


def install_root() -> Path:
    """Install directory to discover models from: ``STRATA_INSTALL_DIR`` if set, else ``ROOT``."""
    raw = (os.environ.get("STRATA_INSTALL_DIR") or "").strip()
    return Path(raw).expanduser() if raw else ROOT


def entry_of(name: str) -> dict:
    models = registry.discover(install_root())
    e = registry.find(models, name)
    if e is None:
        raise SystemExit(f"polystrata: no model named {name!r}.  Installed: " +
                         (", ".join(m["id"] for m in models) or "none (run setup first)"))
    if e["status"] == "unavailable":
        raise SystemExit(f"polystrata: {e['id']} cannot run: {e['problem']}")
    return e


def port_of(entry: dict, asked: int | None) -> int:
    if asked:
        return asked
    try:
        return int(json.loads(Path(entry["config"]).read_text(encoding="utf-8-sig")).get("port") or 8080)
    except (OSError, ValueError):
        return 8080


def list_models(port: int | None, key: str) -> int:
    models = registry.discover(install_root())
    if not models:
        print("no model is installed: run setup (START-HERE.bat, or ./setup.sh)")
        return 1
    code, out = terminal.api(f"http://127.0.0.1:{port or 8080}", "/api/models/current", None, key, timeout=3)
    current = (out.get("model") or {}).get("id") if code == 200 and out.get("loaded") else None
    for e in models:
        print(registry.line(e, current))
    if current:
        print(f"\n* in memory now (the server on port {port or 8080})")
    return 0


class Watch(threading.Thread):
    """The server's hardware readings while a request runs: the most VRAM and RAM in use, the mean loads."""

    def __init__(self, base, key):
        super().__init__(daemon=True)
        self.base, self.key, self.stop, self.rows = base, key, threading.Event(), []

    def run(self):
        while not self.stop.wait(0.5):
            code, out = terminal.api(self.base, "/metrics", None, self.key, timeout=5)
            if code == 200 and out.get("hardware"):
                self.rows.append(out["hardware"])

    def result(self) -> dict:
        self.stop.set()
        self.join()

        def of(key, f):
            vals = [r[key] for r in self.rows if isinstance(r.get(key), (int, float))]
            return f(vals) if vals else None
        gib = lambda v: None if v is None else round(v / 2**30, 2)   # noqa: E731
        mean = lambda v: round(sum(v) / len(v), 1)                    # noqa: E731
        return {"vram_peak_gib": gib(of("gpu_mem_used", max)), "ram_peak_gib": gib(of("ram_used", max)),
                "gpu_util_mean": of("gpu_util", mean), "cpu_util_mean": of("cpu", mean)}


def long_prompt(tokens: int, part: float = 1.0) -> str:
    text = "\n\n".join((ROOT.parent / p).read_text(encoding="utf-8") for p in DOC if (ROOT.parent / p).exists())
    text = (text * (1 + tokens * 4 // max(len(text), 1)))[:int(tokens * 4 * part)]   # about four characters a token
    return "Here is part of a manual:\n\n" + text + "\n\nIn three sentences, what does this software do?"


def run_once(srv: Server, name: str, prompt: str, max_tokens: int) -> dict:
    """One request, timed here and by the engine."""
    import urllib.request
    watch = Watch(srv.base, srv.key)
    watch.start()
    body = {"model": "strata", "messages": [{"role": "user", "content": prompt}], "stream": True,
            "max_tokens": max_tokens, "temperature": 0}
    req = urllib.request.Request(srv.base + "/v1/chat/completions", json.dumps(body).encode(), terminal.headers(srv.key))
    t0, first = time.time(), None
    with urllib.request.urlopen(req, timeout=7200) as r:
        for raw in r:
            line = raw.decode("utf-8", "replace").strip()
            if line.startswith("data: ") and line != "data: [DONE]" and first is None:
                d = json.loads(line[6:]).get("choices", [{}])[0].get("delta", {})
                if d.get("content") or d.get("reasoning_content"):
                    first = time.time() - t0
    hw = watch.result()
    code, out = terminal.api(srv.base, "/metrics", None, srv.key)
    rec = (out.get("requests") or [{}])[0] if code == 200 else {}
    read = (rec.get("prompt_read") if rec.get("prompt_read") is not None else rec.get("prompt_tokens")) or 0
    return {"prompt": name, "prompt_tokens": rec.get("prompt_total"), "output_tokens": rec.get("output_tokens"),
            "ttft_s": round(first, 3) if first is not None else None,
            "prefill_tok_s": round(read / (rec["prompt_ms"] / 1000), 1) if rec.get("prompt_ms") and read else None,
            "decode_tok_s": rec.get("decode_tok_s"),
            "cache_hit_rate": rec.get("hit_rate"),
            "mtp_offered": rec.get("drafts_offered"), "mtp_accepted": rec.get("drafts_accepted"),
            "mtp_acceptance": round(rec["drafts_accepted"] / rec["drafts_offered"], 3)
            if rec.get("drafts_offered") else None,
            **hw}


def benchmark(a) -> int:
    entry = entry_of(a.model)
    srv = Server(entry, port_of(entry, a.port), a.api_key, quiet=True)
    try:
        runs = [run_once(srv, "short", SHORT, a.max_tokens)]
        for n in a.prompt_tokens:
            if entry["context"] and n + a.max_tokens + 512 > entry["context"]:
                print(f"(skipped the {n}-token prompt: the context is {entry['context']})")
                continue
            # Four characters a token is a guess, and a text with tables comes to more: 24000 is 31,600 tokens
            # for one model and more than the 32,768 of the context for another.  A prompt that is refused is cut.
            for part in (1.0, 0.95, 0.9, 0.85):
                try:
                    runs.append(run_once(srv, f"long-{n}", long_prompt(n, part), a.max_tokens))
                    break
                except urllib.error.HTTPError as e:
                    if e.code != 400 or part == 0.85:
                        raise
                    print(f"(the {n}-token prompt does not fit the context: trying {part - 0.05:.0%} of it)")
    finally:
        srv.close()
    report = {"model": entry["id"], "backend": entry["backend"], "quantization": entry["quantization"],
              "context": entry["context"], "max_tokens": a.max_tokens, "runs": runs}
    cols = [("prompt", "prompt"), ("prompt_tokens", "tokens in"), ("output_tokens", "out"), ("ttft_s", "TTFT s"),
            ("prefill_tok_s", "prefill tok/s"), ("decode_tok_s", "decode tok/s"), ("cache_hit_rate", "cache hits"),
            ("mtp_acceptance", "MTP right"), ("vram_peak_gib", "VRAM GiB"), ("ram_peak_gib", "RAM GiB"),
            ("gpu_util_mean", "GPU %"), ("cpu_util_mean", "CPU %")]
    print(f"\n{entry['id']} ({entry['backend']}, {entry['quantization']}, context {entry['context']})")
    print("  ".join(f"{title:>13s}" for _, title in cols))
    for r in runs:
        print("  ".join(f"{'-' if r.get(k) is None else r[k]!s:>13s}" for k, _ in cols))
    print("\nVRAM and RAM are the machine's use at its highest while the request ran, not the engine's alone.")
    if a.json:
        Path(a.json).write_text(json.dumps(report, indent=1), encoding="utf-8")
        print(f"written: {a.json}")
    return 0


def start_server(a) -> int:
    """Start the PolyStrata inference server in the foreground for a configured model."""
    entry = entry_of(a.model)
    port = port_of(entry, a.port)
    cmd = [sys.executable, str(ROOT / "serve" / "server.py"), "--engine", "strata",
           "--config", entry["config"], "--port", str(port)]
    if getattr(a, "host", None):
        cmd += ["--host", a.host]
    if getattr(a, "api_key", ""):
        cmd += ["--api-key", a.api_key]
    if getattr(a, "open", False):
        cmd.append("--open")
    return subprocess.call(cmd, cwd=str(ROOT))


def _is_server_cmd(cmd: list[str] | None) -> bool:
    """True when ``cmd`` launches PolyStrata's ``serve/server.py``."""
    if not cmd:
        return False
    for idx, part in enumerate(cmd[1:], 1):
        norm = part.replace("\\", "/")
        if norm.endswith("/serve/server.py") or norm == "serve/server.py":
            return True
        if (norm.endswith("/server.py") or norm == "server.py") and "--engine" in cmd:
            return True
        if part == "-m" and idx + 1 < len(cmd) and cmd[idx + 1] == "serve.server":
            return True
        if part == "-mserve.server":
            return True
    return False


def _port_from_cmd(cmd: list[str] | None) -> int | None:
    """Infer the HTTP port from a ``serve/server.py`` command line or its config file."""
    if not cmd:
        return None
    cfg_path = None
    for idx, part in enumerate(cmd):
        if part == "--port" and idx + 1 < len(cmd):
            try:
                return int(cmd[idx + 1])
            except ValueError:
                pass
        elif part.startswith("--port="):
            try:
                return int(part.split("=", 1)[1])
            except ValueError:
                pass
        elif part == "--config" and idx + 1 < len(cmd):
            cfg_path = cmd[idx + 1]
        elif part.startswith("--config="):
            cfg_path = part.split("=", 1)[1]
    if cfg_path:
        try:
            val = json.loads(Path(cfg_path).read_text(encoding="utf-8-sig")).get("port")
            if val is not None:
                return int(val)
        except (OSError, ValueError, TypeError):
            pass
    return 8080 if _is_server_cmd(cmd) else None


def _runtime_port(info: dict) -> int | None:
    """Extract the port from a ``runtime.status()`` payload."""
    port = info.get("port")
    if isinstance(port, int) and not isinstance(port, bool):
        return port
    api_url = str(info.get("api_url") or "").strip()
    if api_url:
        from urllib.parse import urlsplit
        try:
            return urlsplit(api_url).port
        except ValueError:
            return None
    return None


def _find_local_servers(port: int | None = None) -> list[dict]:
    """Find running ``serve/server.py`` processes belonging to this PolyStrata install."""
    from strata_control import procs
    ps = procs.psutil
    if ps is None:
        return []
    roots = [ROOT, install_root()]
    server_scripts = [str(r / "serve" / "server.py") for r in roots]
    my_pid = os.getpid()
    found = []
    attrs = ["pid", "name"] if os.name == "nt" else ["pid"]
    for proc in ps.process_iter(attrs):
        pid = proc.info.get("pid")
        if not pid or pid == my_pid:
            continue
        if os.name == "nt":
            name = proc.info.get("name")
            if name and "python" not in name.lower():
                continue
        ident = procs.identify(pid)
        if ident is None:
            continue
        cmd = list(ident.cmd)
        if not _is_server_cmd(cmd):
            continue
        belongs = False
        pcwd = None
        for part in cmd[1:]:
            if any(procs.same_file(part, s) for s in server_scripts):
                belongs = True
                break
            if not os.path.isabs(part) and (part.endswith(".py")):
                if pcwd is None:
                    try:
                        pcwd = proc.cwd()
                    except (ps.Error, OSError):
                        pcwd = ""
                if pcwd and any(procs.same_file(os.path.join(pcwd, part), s) for s in server_scripts):
                    belongs = True
                    break
            if part in ("-m", "-mserve.server"):
                if pcwd is None:
                    try:
                        pcwd = proc.cwd()
                    except (ps.Error, OSError):
                        pcwd = ""
                if pcwd and any(procs.same_file(pcwd, str(r)) for r in roots):
                    belongs = True
                    break
        if not belongs:
            continue
        srv_port = _port_from_cmd(cmd)
        if port is not None and srv_port != port:
            continue
        found.append({"pid": ident.pid, "token": ident.token, "cmd": cmd, "role": "server", "port": srv_port})
    return found


def _candidate_ports(asked: int | None) -> list[int]:
    """Ports to probe when looking for an untracked PolyStrata HTTP server."""
    if asked is not None:
        return [asked]
    ports: list[int] = []
    for entry in registry.discover(install_root()):
        p = port_of(entry, None)
        if p not in ports:
            ports.append(p)
    for p in (8080, 8095):
        if p not in ports:
            ports.append(p)
    return ports


def stop_server(a) -> int:
    """Stop any running PolyStrata engine and server."""
    from strata_control import procs, runtime

    profile = getattr(a, "profile", None) or a.target
    if profile:
        stopped_profile = False
        errors_profile: list[str] = []
        try:
            res = runtime.stop(profile, timeout=120)
            if res.get("ok") or res.get("state") == "stopped":
                print(f"stopped managed runtime {profile!r}")
                stopped_profile = True
            else:
                errors_profile.append(f"managed runtime {profile!r}: {res.get('error') or 'could not stop managed runtime'}")
        except runtime.ProfileError as exc:
            if not (exc.exit_code == 3 and "not managed or is stopped" in str(exc)):
                errors_profile.append(f"managed runtime {profile!r}: {exc}")
        left = procs.end_leftovers(profile=profile, grace=8.0, settle=15.0)
        for item in left.get("ended", []):
            print(f"stopped leftover {item.get('role') or 'process'} (pid {item['pid']})")
            stopped_profile = True
        for item in left.get("stuck", []):
            errors_profile.append(f"leftover {item.get('role') or 'process'} {item['pid']} did not stop")
        for item in left.get("unverifiable", []):
            errors_profile.append(f"leftover {item.get('role') or 'process'} {item['pid']} could not be verified")
        if errors_profile:
            for err in errors_profile:
                print(f"polystrata: {err}", file=sys.stderr)
            return 1
        if not stopped_profile:
            print(f"PolyStrata managed runtime {profile!r} is not running.")
        return 0

    stopped: list[str] = []
    errors: list[str] = []
    seen_server_pids: set[int] = set()
    already_unloaded = False

    # Phase 1: Managed runtimes
    try:
        active = runtime.active_managed_instances()
    except Exception:
        active = []
    for item in active:
        name = item.get("profile")
        if not name:
            continue
        if a.port is not None:
            try:
                info = runtime.status(name)
            except Exception:
                continue
            if _runtime_port(info) != a.port:
                continue
        try:
            res = runtime.stop(name, timeout=120)
        except runtime.ProfileError as exc:
            if exc.exit_code == 3 and "not managed or is stopped" in str(exc):
                continue
            errors.append(f"managed runtime {name!r}: {exc}")
            continue
        if res.get("ok") or res.get("state") == "stopped":
            print(f"stopped managed runtime {name!r}")
            stopped.append(f"managed:{name}")
        else:
            errors.append(f"managed runtime {name!r}: {res.get('error') or 'failed to stop'}")

    # Phase 2: Tracked standalone servers & local checkout servers
    candidates: dict[int, dict] = {}
    for r in procs.records():
        if not procs.is_same(r["pid"], r["token"], r["cmd"]):
            continue
        if r.get("role") == "server":
            srv_port = _port_from_cmd(r["cmd"])
            if a.port is not None and srv_port != a.port:
                continue
            candidates[r["pid"]] = {**r, "port": srv_port}
        else:
            parent = r.get("parent") or {}
            ppid, ptoken = parent.get("pid"), parent.get("token")
            if ppid and ptoken and procs.start_token(ppid) == ptoken:
                pcmd = procs.command_line(ppid)
                if _is_server_cmd(pcmd):
                    srv_port = _port_from_cmd(pcmd)
                    if a.port is not None and srv_port != a.port:
                        continue
                    candidates.setdefault(ppid, {
                        "pid": ppid, "token": ptoken, "cmd": pcmd, "role": "server", "port": srv_port,
                    })
    for srv in _find_local_servers(a.port):
        candidates.setdefault(srv["pid"], srv)

    for srv in candidates.values():
        if a.port is not None and srv.get("port") != a.port:
            continue
        seen_server_pids.add(srv["pid"])
        if os.name == "nt" and srv.get("port"):
            base = f"http://127.0.0.1:{srv['port']}"
            code, health = terminal.api(base, "/health", None, a.api_key, timeout=2)
            if code == 200 and isinstance(health, dict) and health.get("service") == "strata" and health.get("loaded"):
                terminal.api(base, "/unload", {}, a.api_key, timeout=30)
        outcome = procs.end_one(srv, grace=10.0, settle=15.0)
        if outcome == "ended":
            port_note = f" on port {srv['port']}" if srv.get("port") else ""
            print(f"stopped PolyStrata server (pid {srv['pid']}{port_note})")
            stopped.append(f"server:{srv['pid']}")
        elif outcome == "stuck":
            errors.append(f"server process {srv['pid']} did not stop")

    # Phase 3: Leftovers, non-server recorded engines, and pre-record orphans
    if a.port is None:
        left = procs.end_leftovers(grace=8.0, settle=15.0)
        for item in left.get("ended", []):
            print(f"stopped leftover {item.get('role') or 'process'} (pid {item['pid']})")
            stopped.append(f"leftover:{item['pid']}")
        for item in left.get("stuck", []):
            errors.append(f"leftover {item.get('role') or 'process'} {item['pid']} did not stop")
        for item in left.get("unverifiable", []):
            errors.append(f"leftover {item.get('role') or 'process'} {item['pid']} could not be verified")

        for r in procs.records():
            if r.get("role") == "engine" and not r.get("profile") and procs.is_same(r["pid"], r["token"], r["cmd"]):
                outcome = procs.end_one(r, grace=8.0, settle=15.0)
                if outcome == "ended":
                    print(f"stopped PolyStrata engine (pid {r['pid']})")
                    stopped.append(f"engine:{r['pid']}")
                elif outcome == "stuck":
                    errors.append(f"engine process {r['pid']} did not stop")

        seen_exes: set[str] = set()
        for entry in registry.discover(install_root()):
            exe = entry.get("exe")
            if exe and exe not in seen_exes:
                seen_exes.add(exe)
                for item in procs.end_orphans(exe, grace=8.0, settle=15.0):
                    if item.get("outcome") == "ended":
                        print(f"stopped orphan engine (pid {item['pid']})")
                        stopped.append(f"orphan:{item['pid']}")
                    elif item.get("outcome") == "stuck":
                        errors.append(f"orphan engine {item['pid']} did not stop")
    elif seen_server_pids:
        for r in procs.records():
            parent = r.get("parent") or {}
            if parent.get("pid") in seen_server_pids and procs.is_same(r["pid"], r["token"], r["cmd"]):
                outcome = procs.end_one(r, grace=8.0, settle=15.0)
                if outcome == "ended":
                    print(f"stopped PolyStrata {r.get('role') or 'process'} (pid {r['pid']})")
                    stopped.append(f"child:{r['pid']}")
                elif outcome == "stuck":
                    errors.append(f"process {r['pid']} did not stop")

    # Phase 4: HTTP /unload fallback
    if not stopped and not errors:
        for p in _candidate_ports(a.port):
            base = f"http://127.0.0.1:{p}"
            code, health = terminal.api(base, "/health", None, a.api_key, timeout=2)
            if code == 200 and isinstance(health, dict) and health.get("service") == "strata":
                if health.get("loaded"):
                    ucode, ubody = terminal.api(base, "/unload", {}, a.api_key, timeout=60)
                    if ucode == 200:
                        print(f"unloaded engine on port {p} (close the untracked server's terminal to stop the HTTP server itself)")
                        stopped.append(f"unload:{p}")
                    elif ucode == 409:
                        errors.append(f"server on port {p} is busy running a request; wait for it to finish and retry")
                    elif ucode == 401:
                        errors.append(f"server on port {p} requires an API key (pass --api-key or set STRATA_API_KEY)")
                    else:
                        msg = (ubody.get("error") or {}).get("message") if isinstance(ubody, dict) else None
                        errors.append(f"could not unload engine on port {p}: {msg or f'HTTP {ucode}'}")
                else:
                    print(f"engine on port {p} is already unloaded (HTTP server is still listening)")
                    already_unloaded = True

    if errors:
        for err in errors:
            print(f"polystrata: {err}", file=sys.stderr)
        return 1
    if not stopped and not already_unloaded:
        print(f"no running engine found on port {a.port}" if a.port is not None else "PolyStrata engine is not running.")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("command", nargs="?", choices=["chat", "benchmark", "start", "stop"], default="chat")
    ap.add_argument("target", nargs="?", help=argparse.SUPPRESS)
    ap.add_argument("--list-models", action="store_true", help="the installed models, and which is in memory")
    ap.add_argument("--model", help="a model's name, as --list-models shows it (a part of it is enough when only "
                                    "one name has it)")
    ap.add_argument("--port", type=int, help="the server's port (default: the model's own, from its config)")
    ap.add_argument("--profile", help="stop: stop a specific managed runtime profile")
    ap.add_argument("--host", help="start: override the server's bind address")
    ap.add_argument("--open", action="store_true", help="start: open the Monitor page in a browser")
    ap.add_argument("--api-key", default=os.environ.get("STRATA_API_KEY", ""))
    ap.add_argument("--think", default="medium", choices=["none", "low", "medium", "high"])
    ap.add_argument("--max-tokens", type=int, help="a reply's length (chat: 4096, benchmark: 256)")
    ap.add_argument("--prompt-tokens", type=lambda s: [int(x) for x in s.split(",")], default=[2000, 8000],
                    help="benchmark: the long prompts' sizes in tokens, roughly (default 2000,8000)")
    ap.add_argument("--json", help="benchmark: also write the figures to this file")
    a = ap.parse_args(argv)
    if a.command == "stop":
        return stop_server(a)
    if not a.model and a.target:
        a.model = a.target
    if a.list_models:
        return list_models(a.port, a.api_key)
    if not a.model:
        ap.error("give --model <name> (see --list-models)")
    if a.command == "start":
        return start_server(a)
    if a.command == "benchmark":
        a.max_tokens = a.max_tokens or 256
        return benchmark(a)
    entry = entry_of(a.model)
    srv = Server(entry, port_of(entry, a.port), a.api_key)
    try:
        return terminal.chat(srv.base, a.think, a.max_tokens or 4096, a.api_key)
    finally:
        srv.close()


if __name__ == "__main__":
    sys.exit(main())
