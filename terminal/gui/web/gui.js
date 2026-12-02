/* PolyStrata engine cockpit. Plain JS, like the server's web page: no build step.
   The window (pywebview) makes every bridge call a promise on window.pywebview.api. */

"use strict";
const $ = (id) => document.getElementById(id);
const api = () => window.pywebview && window.pywebview.api;

const STAGES = ["engine", "model", "config", "tune", "start", "access"];
const WORDS = {
  running: "Running", starting: "Starting\u2026", stopped: "Stopped", failed: "Failed",
  stale: "Lost track", empty: "Not set up",
};

const state = {
  view: "run", preset: localStorage.getItem("gui.preset") || "",
  engine: null, server: null, hardware: null,
  speedHistory: [], lastEngineState: null, logTick: 0,
};

/* ------------------------------------------------------------------ helpers */
function text(id, value) { const el = $(id); const v = String(value); if (el.textContent !== v) el.textContent = v; }
function num(v, digits = 0) { return (typeof v === "number" && isFinite(v)) ? v.toFixed(digits) : "\u2014"; }
function seconds(s) {
  if (typeof s !== "number" || !isFinite(s)) return "\u2014";
  if (s < 10) return s.toFixed(1) + " s";
  if (s < 90) return Math.round(s) + " s";
  return Math.floor(s / 60) + " m " + String(Math.round(s % 60)).padStart(2, "0") + " s";
}
function gb(mib, digits = 1) { return (typeof mib === "number" && isFinite(mib)) ? (mib / 1024).toFixed(digits) : null; }
function call(method, ...args) {
  const a = api();
  if (!a) return Promise.reject(new Error("no window api"));
  return a[method](...args).then((r) => r, (e) => { throw new Error(String(e && e.message || e)); });
}
function swap() {                                   // the one authored moment: fields flip in place
  for (const id of ["gx-status-line", "go"]) {
    const el = $(id); el.classList.remove("gx-swap"); void el.offsetWidth; el.classList.add("gx-swap");
  }
}

/* ------------------------------------------------------------------ tabs */
function setView(name) {
  state.view = name;
  for (const tab of document.querySelectorAll(".st-tab")) tab.setAttribute("aria-selected", String(tab.dataset.view === name));
  for (const view of document.querySelectorAll(".gx-view")) {
    const on = view.id === "view-" + (name === "pc" ? "pc" : name);
    view.classList.toggle("on", on); view.hidden = !on;
  }
  if ((name === "pc" || name === "config") && !state.hardware)
    call("hardware").then((h) => { state.hardware = h; renderPC(); renderCards(h); }).catch(() => {});
}
for (const tab of document.querySelectorAll(".st-tab")) tab.addEventListener("click", () => setView(tab.dataset.view));

/* ------------------------------------------------------------------ theme */
$("theme-btn").addEventListener("click", () => {
  const dark = document.documentElement.dataset.theme !== "dark";
  document.documentElement.dataset.theme = dark ? "dark" : "light";
  try { localStorage.setItem("strata.theme", dark ? "dark" : "light"); } catch (e) {}
  $("theme-icon").setAttribute("href", dark ? "#i-sun" : "#i-moon");
});
{
  const dark = document.documentElement.dataset.theme === "dark";
  $("theme-icon").setAttribute("href", dark ? "#i-sun" : "#i-moon");
}

/* ------------------------------------------------------------------ the pill */
function setPill(engineState, extra) {
  const pill = $("pill");
  pill.dataset.state = engineState || "empty";
  text("pill-text", extra || WORDS[engineState] || "Checking\u2026");
}

/* ------------------------------------------------------------------ run view */
function renderRun(st) {
  const deck = $("deck"), empty = $("run-empty");
  const engineState = st ? st.state : "stopped";
  const s = state.server, serving = s && s.state === "serving" && s.status;
  const shown = engineState === "starting" ? "starting"
    : engineState === "failed" ? "failed" : engineState === "stale" ? "stale"
    : engineState === "ready" ? "running" : "stopped";
  const model = (serving && s.status.model) || (state.presetInfo && (state.presetInfo.model || state.presetInfo.name)) || "\u2014";
  const tile = $("tile-state");
  if (shown !== state.lastEngineState) { swap(); state.lastEngineState = shown; }
  tile.dataset.state = shown;
  setPill(shown);

  deck.hidden = false; empty.hidden = true;
  text("gx-model", model);

  const statusLine = $("gx-status-line");
  statusLine.classList.toggle("is-live", shown === "running");

  // the primary control changes meaning with the state
  const go = $("go");
  go.classList.remove("st-btn--primary", "st-btn--secondary");
  go.style.color = ""; go.style.borderColor = "";
  if (shown === "running" || shown === "starting") {
    go.classList.add("st-btn--secondary");
    if (shown === "starting") text("go", "Cancel the start");
    else {
      text("go", "Stop the engine");
      go.style.color = "var(--st-danger-text)"; go.style.borderColor = "var(--st-danger)";
    }
  } else {
    go.classList.add("st-btn--primary");
    text("go", shown === "failed" ? "Try again" : "Start the engine");
  }

  // the state tile's own words
  if (shown === "running") {
    const live = s && s.status;
    text("gx-status-line", live
      ? `Serving on 127.0.0.1:${(state.presetInfo && state.presetInfo.port) || 8095} \u00b7 up ${seconds(s.status.uptime_s)}`
      : "The engine is up; the server's numbers are on their way\u2026");
  } else if (shown === "starting") {
    const events = (st.events || []), last = events[events.length - 1];
    text("gx-status-line", last ? last.text : `Starting\u2026 ${seconds(st.since_s ?? 0)}`);
  } else if (shown === "failed") {
    text("gx-status-line", "The engine could not start.");
  } else if (shown === "stale") {
    text("gx-status-line", st.error || "The engine's caretaker is gone.");
  } else {
    text("gx-status-line", state.presetInfo ? "Not running. The model starts with your saved choices." : "\u2014");
  }

  // steps + progress while starting
  const steps = $("gx-steps"), load = $("gx-load");
  $("tile-plan").hidden = shown === "running" || shown === "starting";   // the plan is a pre-start aid
  if (shown === "starting") {
    steps.hidden = false; load.hidden = false;
    const events = st.events || [];
    const stage = events.length ? events[events.length - 1].stage : STAGES[0];
    const doneIdx = STAGES.indexOf(stage);
    steps.replaceChildren(...STAGES.map((name, i) => {
      const li = document.createElement("li");
      li.textContent = name;
      if (i < doneIdx) li.className = "done"; else if (i === doneIdx) li.className = "now";
      return li;
    }));
    const pct = events.reduce((a, e) => (typeof e.pct === "number" ? e.pct : a), 0);
    $("gx-load-bar").style.width = Math.max(4, pct) + "%";
  } else { steps.hidden = true; load.hidden = true; }

  // failure card
  const fail = $("gx-fail");
  if (shown === "failed" && st.error) { fail.hidden = false; text("gx-fail-text", st.error); text("gx-fail-next", st.next || ""); }
  else if (shown === "stale") { fail.hidden = false; text("gx-fail-text", st.error || st.next_action || ""); text("gx-fail-next", st.next || ""); }
  else fail.hidden = true;

  // meters that are true even before the server answers
  if (state.presetInfo) text("m-context", state.presetInfo.context ? Number(state.presetInfo.context).toLocaleString("en-US") : "\u2014");
  if (serving) renderLive(s);
}

function renderLive(s) {
  const st = s.status;
  const t = st.last_timings || {};
  const speed = t.predicted_per_second;
  if (typeof speed === "number") {
    text("m-speed", speed.toFixed(1));
    text("speed-num", speed.toFixed(1));
    state.speedHistory.push({ t: Date.now(), v: speed });
    if (state.speedHistory.length > 48) state.speedHistory.shift();
    drawHistory();
  }
  text("m-requests", st.activity ? Number(st.activity.requests).toLocaleString("en-US") : "\u2014");
  const gpu = st.machine && st.machine.gpu;
  if (gpu && typeof gpu.used_mib === "number" && typeof gpu.total_mib === "number") {
    text("vram-num", `${gb(gpu.used_mib)} / ${gb(gpu.total_mib, 0)}`);
    text("vram-unit", "GB used");
    $("vram-bar").style.width = Math.min(100, 100 * gpu.used_mib / gpu.total_mib) + "%";
  }
  const ram = st.machine && st.machine.ram;
  if (ram && typeof ram.used_gib === "number" && typeof ram.total_gib === "number") {
    text("ram-num", `${num(ram.used_gib, 1)} / ${num(ram.total_gib, 0)}`);
    text("ram-unit", "GB used");
    $("ram-bar").style.width = Math.min(100, 100 * ram.used_gib / ram.total_gib) + "%";
  }
  const v = st.vram || {};
  if (typeof v.expert_cache_mib === "number" && typeof v.expert_cache_full_mib === "number" && v.expert_cache_full_mib > 0) {
    const pct = 100 * v.expert_cache_mib / v.expert_cache_full_mib;
    if (pct < 95) {
      $("tile-warm").hidden = false;
      text("warm-text", `Expert cache filling \u2014 ${Math.round(pct)}%`);
      $("warm-bar").style.width = pct + "%";
    } else $("tile-warm").hidden = true;
    text("vram-note", typeof v.expert_slots === "number"
      ? `expert cache holds ${Number(v.expert_slots).toLocaleString("en-US")} experts in graphics memory`
      : "");
  } else text("vram-note", "");
  // recent requests, newest first
  const rows = ((s.requests && s.requests.requests) || []).slice(-3).reverse();
  $("req-rows").replaceChildren(...rows.map((r) => {
    const div = document.createElement("div"); div.className = "gx-req";
    const time = document.createElement("span"); time.className = "t"; time.textContent = new Date(r.started_at * 1000).toLocaleTimeString();
    const ep = document.createElement("span"); ep.className = "ep"; ep.textContent = `POST ${r.path}`;
    const badge = document.createElement("span"); badge.className = "st-badge " + badgeClass(r.state); badge.textContent = r.state;
    const took = document.createElement("span"); took.className = "d"; took.textContent = seconds(r.wallclock_s);
    div.append(time, ep, badge, took);
    return div;
  }));
  renderMonitor(s);
}

function badgeClass(state) {
  return { done: "st-badge--generating", running: "st-badge--reading", queued: "st-badge--queued",
           waiting: "st-badge--queued", error: "st-badge--error", cancelled: "" }[state] || "";
}

function drawHistory() {
  const h = state.speedHistory.slice(-7);
  $("speed-bars").replaceChildren(...h.map((p, i) => {
    const bar = document.createElement("i");
    const max = Math.max(...state.speedHistory.map((x) => x.v), 1);
    bar.style.height = Math.max(8, 100 * p.v / max) + "%";
    if (i === h.length - 1) bar.className = "last";
    return bar;
  }));
  const pts = state.speedHistory.slice(-40);
  $("gx-spark").style.opacity = pts.length > 2 ? 1 : 0;   // one or two samples draw a flat rule, not a line
  if (pts.length > 1) {
    const max = Math.max(...pts.map((p) => p.v), 1);
    $("gx-spark-line").setAttribute("points",
      pts.map((p, i) => `${(240 * i / (pts.length - 1)).toFixed(1)},${(32 - 26 * p.v / max).toFixed(1)}`).join(" "));
  }
}

/* ------------------------------------------------------------------ log tail */
function renderTail(lines) {
  const BAD = ["error", "fail", "refus", "cannot", "could not", "not be"];
  $("log-lines").replaceChildren(...lines.map((line) => {
    const el = document.createElement("span");
    el.textContent = line + "\n";
    if (BAD.some((b) => line.toLowerCase().includes(b))) {
      const mark = document.createElement("mark"); mark.textContent = line + "\n";
      return mark;
    }
    return el;
  }));
  const pre = $("log-lines"); pre.scrollTop = pre.scrollHeight;
}

/* ------------------------------------------------------------------ plan */
function renderPlan(p) {
  const lines = $("plan-lines");
  const rows = [];
  for (const e of p.events || []) if (e.text) rows.push({ text: e.text, level: e.level });
  for (const w of p.warnings || []) rows.push({ text: w, level: "warn" });
  lines.replaceChildren(...rows.map((r) => {
    const span = document.createElement("span");
    const t = r.text.toLowerCase();
    span.className = r.level === "warn" || t.includes("tight") ? "warn"
      : r.level === "error" ? "err" : (t.includes("fits:") || t.includes("recommended")) ? "good" : "";
    span.textContent = r.text;
    return span;
  }));
  const blocked = $("plan-blocked");
  if (p.blocked) { blocked.hidden = false; text("plan-blocked-text", p.blocked.text); text("plan-blocked-next", p.blocked.next || ""); }
  else blocked.hidden = true;
  setView("run");
}

/* ------------------------------------------------------------------ configure */
function renderCards(hw) {
  const box = $("cfg-cards"); box.replaceChildren();
  const gpus = (hw && hw.gpus) || [];
  if (!gpus.length) { const p = document.createElement("p"); p.className = "gx-note"; p.textContent = "No graphics card was found."; box.append(p); }
  for (const g of gpus) {
    const row = document.createElement("label"); row.className = "gx-card-row";
    const cb = document.createElement("input"); cb.type = "checkbox"; cb.dataset.index = String(g.index); cb.disabled = $("cfg-gpus-auto").checked;
    const name = document.createElement("span"); name.textContent = g.name || `card ${g.index}`;
    const size = document.createElement("span"); size.className = "num";
    size.textContent = g.vram_total_mib ? `${gb(g.vram_total_mib, 0)} GB` : "";
    row.append(cb, name, size); box.append(row);
  }
}
$("cfg-gpus-auto").addEventListener("change", (e) => {
  for (const cb of document.querySelectorAll("#cfg-cards input")) cb.disabled = e.target.checked;
});

function fillConfig(p) {
  text("cfg-name", p.name);
  text("cfg-model", (p.family && p.model) ? `${p.model} (${p.family})` : (p.model || "\u2014"));
  $("cfg-context").value = p.context ?? "";
  $("cfg-kv").value = p.kv ?? "";
  $("cfg-parallel").value = p.parallel ?? "";
  $("cfg-draft").value = p.drafting ?? "";
  $("cfg-port").value = p.port ?? 8095;
  $("cfg-access").value = p.access || "local";
  $("cfg-listen").value = p.listen || "";
  $("cfg-listen-row").hidden = $("cfg-access").value !== "address";
  $("cfg-key").value = "";
  text("cfg-key-note", p.api_key === "set" ? "a key is set" : "no key");
  $("cfg-extra").value = Object.entries(p.extra || {}).map(([k, v]) => `${k}=${v}`).join("\n");
  accessNote();
  state.presetInfo = p;
  if (state.hardware) renderCards(state.hardware);
}
function accessNote() {
  const a = $("cfg-access").value;
  const note = $("cfg-access-note");
  const hasKey = $("cfg-key-note").textContent.includes("is set");
  note.textContent = a === "local" ? "Only this computer can connect. The safe default."
    : `The server is reachable beyond this computer${hasKey ? ", and a key protects it" : " WITHOUT a key \u2014 type one below"}`
      + (a === "cloudflare" || a === "tailscale" ? " through the tunnel." : ".");
  note.style.color = a === "local" ? "" : "var(--st-warn-text)";
}
$("cfg-access").addEventListener("change", () => {
  $("cfg-listen-row").hidden = $("cfg-access").value !== "address"; accessNote();
});

$("cfg-form").addEventListener("submit", (e) => {
  e.preventDefault();
  if (!state.preset) return;
  const int = (v) => { const n = parseInt(v, 10); return isFinite(n) ? n : null; };
  const patch = {
    context: int($("cfg-context").value), kv: $("cfg-kv").value || null,
    parallel: int($("cfg-parallel").value), drafting: $("cfg-draft").value || null,
    gpus: $("cfg-gpus-auto").checked ? null
      : [...document.querySelectorAll("#cfg-cards input:checked")].map((cb) => parseInt(cb.dataset.index, 10)),
    port: int($("cfg-port").value) || 8095, access: $("cfg-access").value,
    listen: $("cfg-access").value === "address" ? ($("cfg-listen").value || null) : null,
    extra: {},
  };
  if ($("cfg-key").value.trim()) patch.api_key = $("cfg-key").value.trim();
  for (const line of $("cfg-extra").value.split("\n")) {
    const i = line.indexOf("=");
    if (i > 0) patch.extra[line.slice(0, i).trim()] = line.slice(i + 1).trim();
  }
  call("save_preset", state.preset, patch).then(() => {
    text("cfg-msg", "Saved. The next start uses these choices.");
    setTimeout(() => text("cfg-msg", ""), 4000);
    return refreshPresets();
  }).catch((err) => text("cfg-msg", "The preset could not be saved: " + err.message));
});

/* ------------------------------------------------------------------ monitor */
function renderMonitor(s) {
  if (state.view !== "monitor") return;
  const st = s.status;
  if (!st) { text("mon-line", "The server is not answering."); text("mon-src", ""); return; }
  text("mon-src", `127.0.0.1:${(state.presetInfo && state.presetInfo.port) || 8095} \u00b7 updates every 2 s`);
  const slots = st.concurrency ? st.concurrency.serving : "?";
  text("mon-line", `${st.model || "the model"} ${st.loaded ? "is loaded" : "is not loaded"} \u00b7 up ${seconds(st.uptime_s)} \u00b7 ${slots} slot${slots === 1 ? "" : "s"}`);
  const t = st.last_timings || {};
  text("mon-speed", typeof t.predicted_per_second === "number" ? t.predicted_per_second.toFixed(1) : "\u2014");
  const gpu = st.machine && st.machine.gpu;
  text("mon-gpu", gpu ? `${num(gpu.util_pct)}% \u00b7 ${num(gpu.temp_c)}\u00b0C` : "\u2014");
  text("mon-req", st.activity ? Number(st.activity.requests).toLocaleString("en-US") : "\u2014");
  const rows = ((s.requests && s.requests.requests) || []).slice(-20).reverse();
  $("mon-rows").replaceChildren(...rows.map((r) => {
    const tr = document.createElement("tr");
    const time = document.createElement("td"); time.textContent = new Date(r.started_at * 1000).toLocaleTimeString();
    const ep = document.createElement("td"); ep.textContent = `POST ${r.path}`;
    const badge = document.createElement("td");
    const b = document.createElement("span"); b.className = "st-badge " + badgeClass(r.state); b.textContent = r.state;
    badge.append(b);
    const took = document.createElement("td"); took.className = "num"; took.textContent = seconds(r.wallclock_s);
    const http = document.createElement("td"); http.className = "num"; http.textContent = r.http_status ?? "\u2014";
    tr.append(time, ep, badge, took, http);
    return tr;
  }));
}

/* ------------------------------------------------------------------ this PC */
function renderPC() {
  const hw = state.hardware || {};
  const cards = $("pc-cards"); cards.replaceChildren();
  const title = document.createElement("span"); title.className = "gx-lab"; title.textContent = "Graphics cards";
  cards.append(title);
  for (const g of hw.gpus || []) {
    const row = document.createElement("div"); row.className = "gx-card-row";
    const name = document.createElement("span"); name.textContent = g.name || `card ${g.index}`;
    const size = document.createElement("span"); size.className = "num";
    size.textContent = g.vram_total_mib ? `${gb(g.vram_total_mib, 0)} GB` : "";
    row.append(name, size); cards.append(row);
  }
  if (!(hw.gpus || []).length) { const p = document.createElement("p"); p.className = "gx-note"; p.textContent = "No graphics card was found."; cards.append(p); }
  const rest = $("pc-rest"); rest.replaceChildren();
  const mem = hw.memory || {};
  if (typeof mem.total_mib === "number") {
    const row = document.createElement("div"); row.className = "gx-frow";
    const lab = document.createElement("span"); lab.className = "gx-flab"; lab.textContent = "System memory";
    const val = document.createElement("span");
    val.textContent = `${gb(mem.total_mib - (mem.available_mib || 0), 1)} of ${gb(mem.total_mib, 1)} GB used`;
    row.append(lab, val); rest.append(row);
  }
  const cpu = hw.cpu || {};
  if (cpu.model) {
    const row = document.createElement("div"); row.className = "gx-frow";
    const lab = document.createElement("span"); lab.className = "gx-flab"; lab.textContent = "Processor";
    const val = document.createElement("span");
    val.textContent = `${cpu.model} \u00b7 ${cpu.logical || "?"} logical cores`;
    row.append(lab, val); rest.append(row);
  }
}

/* ------------------------------------------------------------------ actions */
$("go").addEventListener("click", () => {
  const shown = state.lastEngineState;
  if (shown === "running" || shown === "ready") {
    const inFlight = state.server && state.server.status && state.server.status.activity
      ? state.server.status.activity.in_flight : 0;
    if (inFlight > 0 && !window.confirm(`A request is still running (${inFlight}). Stop anyway?`)) return;
    call("stop", state.preset).catch((err) => text("gx-status-line", "The engine could not be stopped: " + err.message));
  } else if (shown === "starting") {
    call("stop", state.preset).catch(() => {});
  } else {
    call("start", state.preset).then((r) => {
      if (!r.ok) text("gx-status-line", r.error || "The start did not begin.");
    }).catch((err) => text("gx-status-line", "The start did not begin: " + err.message));
  }
});
$("go-configure").addEventListener("click", () => setView("config"));
$("btn-plan").addEventListener("click", () => {
  if (!state.preset) return;
  $("plan-lines").replaceChildren();
  call("plan", state.preset).then(renderPlan).catch((err) => renderPlan({ blocked: { text: "The plan could not be checked: " + err.message } }));
});
$("btn-open-logs").addEventListener("click", () => call("open_logs", state.preset).catch(() => {}));
$("pc-logs").addEventListener("click", () => call("open_logs", state.preset).catch(() => {}));
$("btn-open-docs").addEventListener("click", () => call("open_docs").catch(() => {}));
$("pc-docs").addEventListener("click", () => call("open_docs").catch(() => {}));
$("btn-recheck").addEventListener("click", () => refreshPresets(true));
$("req-more").addEventListener("click", () => setView("monitor"));
$("preset-select").addEventListener("change", (e) => {
  state.preset = e.target.value; localStorage.setItem("gui.preset", state.preset);
  state.server = null; state.speedHistory = []; state.lastEngineState = null;
  loadConfig();
});

/* ------------------------------------------------------------------ refresh loop */
function refreshPresets(keep) {
  return call("presets").then((r) => {
    const list = r.presets || [];
    const sel = $("preset-select");
    sel.replaceChildren(...list.map((p) => {
      const o = document.createElement("option"); o.value = p.name;
      o.textContent = p.name + (p.model ? ` \u00b7 ${p.model}` : "");
      return o;
    }));
    if (!list.length) { $("deck").hidden = true; $("run-empty").hidden = false; setPill("empty"); state.preset = ""; return list; }
    if (!list.some((p) => p.name === state.preset) || !keep && !state.preset) {
      state.preset = state.preset && list.some((p) => p.name === state.preset) ? state.preset : list[0].name;
    }
    sel.value = state.preset;
    $("run-empty").hidden = true; $("deck").hidden = false;
    return list;
  });
}

function loadConfig() {
  if (!state.preset) return;
  call("read_preset", state.preset).then((p) => { state.presetInfo = p; fillConfig(p); renderRun(state.engine); }).catch(() => {});
}

function tick() {
  if (!api()) return;
  refreshPresets(true).then(() => {
    if (!state.preset) return null;
    return call("status", state.preset).then((st) => { state.engine = st; renderRun(st); return st; });
  }).then((st) => {
    if (!state.preset || !st) return;
    const serving = st.state === "ready";
    const job = serving || state.view === "monitor"
      ? call("server_data", state.preset).then((s) => { state.server = s; if (s.state !== "serving") renderRun(st); else renderRun(st); })
      : Promise.resolve();
    return job.then(() => {
      if (++state.logTick % 2 === 0 || st.state === "failed" || st.state === "starting")
        return call("tail", state.preset, 40).then((r) => renderTail(r.lines || []));
    });
  }).catch((e) => console.warn("cockpit refresh failed:", e));
}

/* ------------------------------------------------------------------ boot */
function boot() {
  refreshPresets().then(() => { if (state.preset) loadConfig(); });
  setView("run");
  setInterval(tick, 2000);
  tick();
}

if (api()) boot();
else {
  window.addEventListener("pywebviewready", boot);
  setTimeout(() => { if (!api()) $("banner").hidden = false; }, 2500);
}
