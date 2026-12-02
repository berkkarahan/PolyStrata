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
  catalogRows: [], catalogReason: "", unavailableModels: [], computer: "",
  modelFilter: "all", modelQuery: "",
  contexts: null, draftPick: null, draftContext: null, keyRemove: false,
  planTimer: 0, planKey: "", planSeq: 0, stripPlan: null,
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
  if (name === "config") {
    if (state.preset) { runStripPlan(); updateStripStart(); }
    else fillDraft();                       // no preset yet: the form is a draft until Save names it
  }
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
  if (state.view === "config") updateStripStart();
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
    cb.addEventListener("change", schedulePlan);
    const name = document.createElement("span"); name.textContent = g.name || `card ${g.index}`;
    const size = document.createElement("span"); size.className = "num";
    size.textContent = g.vram_total_mib ? `${gb(g.vram_total_mib, 0)} GB` : "";
    row.append(cb, name, size); box.append(row);
  }
}
$("cfg-gpus-auto").addEventListener("change", (e) => {
  for (const cb of document.querySelectorAll("#cfg-cards input")) cb.disabled = e.target.checked;
  schedulePlan();
});

/* ------------------------------------------------------------------ the model chooser */

const VERDICT_CLASS = { fits: "fits", slower: "warn", tight: "warn", disk: "warn", no: "err" };

function ctxLabel(n) {
  if (n >= 1048576 && n % 1048576 === 0) return (n / 1048576) + "M";
  if (n % 1024 === 0) return (n / 1024) + "K";
  return String(n);
}

function currentOnlyRow() {
  const p = state.presetInfo || {};
  if (p.model_path) return { own: true, family: p.family, model: null, title: String(p.model_path).split(/[\\/]/).pop() || "Your own model files",
    about: "", installed: true, recommended: false, verdict: "", words: "", download_gb: 0, memory_gb: 0, fit_gb: 0, current: true };
  if (p.family && p.model) return { own: false, family: p.family, model: p.model, title: `${p.model} (${p.family})`,
    about: "", installed: false, recommended: false, verdict: "", words: "", download_gb: null, memory_gb: null, fit_gb: null, current: true };
  return null;
}

function isPicked(r) {
  if (r.own) return state.draftPick === "own";
  return !!state.draftPick && state.draftPick !== "own" && state.draftPick.family === r.family && state.draftPick.model === r.model;
}

function modelMatchesFilter(r, filter) {
  if (filter === "fits") return r.verdict === "fits" || !!r.own;
  if (filter === "installed") return !!r.installed || !!r.own;
  return true;
}

function modelMatchesQuery(r, tokens) {
  if (!tokens.length) return true;
  const hay = [r.title, r.family, r.family_title, r.model, r.about, r.words].filter(Boolean).join(" ").toLowerCase();
  return tokens.every((tok) => hay.includes(tok));
}

function resetModelFilters() {
  state.modelFilter = "all";
  state.modelQuery = "";
  const search = $("cfg-model-search");
  if (search) search.value = "";
  for (const btn of document.querySelectorAll("#cfg-model-filters .gx-filter")) {
    const on = btn.dataset.filter === "all";
    btn.classList.toggle("on", on);
    btn.setAttribute("aria-pressed", String(on));
  }
}

function updateModelFilterUI(allRows, visibleCount) {
  const bar = $("cfg-models-bar");
  if (bar) bar.hidden = allRows.length <= 1;
  const counts = {
    all: allRows.length,
    fits: allRows.filter((r) => modelMatchesFilter(r, "fits")).length,
    installed: allRows.filter((r) => modelMatchesFilter(r, "installed")).length,
  };
  const labels = { all: "All", fits: "Fits", installed: "Installed" };
  for (const btn of document.querySelectorAll("#cfg-model-filters .gx-filter")) {
    const f = btn.dataset.filter;
    const on = f === state.modelFilter;
    btn.classList.toggle("on", on);
    btn.setAttribute("aria-pressed", String(on));
    if (labels[f]) btn.textContent = `${labels[f]} (${counts[f] ?? 0})`;
  }
  const filtered = state.modelFilter !== "all" || (state.modelQuery || "").trim() !== "";
  text("cfg-models-count", !allRows.length ? ""
    : filtered || visibleCount !== allRows.length ? `Showing ${visibleCount} of ${allRows.length} models`
    : `${allRows.length} ${allRows.length === 1 ? "model" : "models"}`);
}

function renderModels() {
  const rows = state.catalogRows || [];
  const tokens = (state.modelQuery || "").trim().toLowerCase().split(/\s+/).filter(Boolean);
  const visible = rows.filter((r) => modelMatchesFilter(r, state.modelFilter) && modelMatchesQuery(r, tokens));
  updateModelFilterUI(rows, visible.length);
  if (rows.length && !visible.length) {
    const empty = document.createElement("div"); empty.className = "gx-models-empty";
    const msg = document.createElement("span"); msg.textContent = "No models match this filter.";
    const resetBtn = document.createElement("button"); resetBtn.type = "button"; resetBtn.className = "gx-link";
    resetBtn.textContent = "Show all models";
    resetBtn.addEventListener("click", () => { resetModelFilters(); renderModels(); });
    empty.append(msg, resetBtn);
    $("cfg-models").replaceChildren(empty);
  } else {
    $("cfg-models").replaceChildren(...visible.map((r) => {
      const lab = document.createElement("label"); lab.className = "gx-model";
      const input = document.createElement("input"); input.type = "radio"; input.name = "cfg-model-pick";
      input.value = r.own ? "own" : `${r.family}:${r.model}`; input.checked = isPicked(r);
      input.addEventListener("change", () => { if (input.checked) pickModel(r); });
      const main = document.createElement("span"); main.className = "gx-model__main";
      const titleRow = document.createElement("span"); titleRow.className = "gx-model__title-row";
      const title = document.createElement("span"); title.className = "gx-model__title"; title.textContent = r.title;
      titleRow.append(title);
      if (r.experimental) {
        const exp = document.createElement("span"); exp.className = "gx-tag"; exp.textContent = "experimental";
        titleRow.append(exp);
      }
      main.append(titleRow);
      if (r.about) {
        const about = document.createElement("span"); about.className = "gx-model__about"; about.textContent = r.about;
        main.append(about);
      }
      const words = document.createElement("span"); words.className = "gx-model__words " + (VERDICT_CLASS[r.verdict] || "");
      words.textContent = r.sentence || r.words || (r.installed ? "on this computer" : "");
      main.append(words);
      const side = document.createElement("span"); side.className = "gx-model__side";
      if (r.recommended) { const b = document.createElement("span"); b.className = "rec"; b.textContent = "Recommended"; side.append(b); }
      if (r.current) { const c = document.createElement("span"); c.textContent = "this preset"; side.append(c); }
      else if (r.installed) { const c = document.createElement("span"); c.textContent = "on this computer"; side.append(c); }
      else if (r.download_gb) { const d = document.createElement("span"); d.textContent = `~${Math.round(r.download_gb)} GB to download`; side.append(d); }
      const mem = !r.own ? (r.fit_gb || r.memory_gb) : 0;
      if (mem) { const m = document.createElement("span"); m.textContent = `~${Math.round(mem)} GB RAM+VRAM`; side.append(m); }
      lab.append(input, main, side);
      return lab;
    }));
  }
  const un = state.unavailableModels || [];
  const parts = [];
  if (state.catalogReason) parts.push(state.catalogReason);
  if (un.length) parts.push(`Not available on this PC: ${un.slice(0, 3).map((u) => u.reason ? `${u.title} (${u.reason})` : u.title).join(", ")}.`);
  text("cfg-models-note", parts.join(" "));
}

$("cfg-model-search").addEventListener("input", (e) => {
  state.modelQuery = e.target.value;
  renderModels();
});
$("cfg-model-filters").addEventListener("click", (e) => {
  const btn = e.target.closest(".gx-filter");
  if (!btn) return;
  state.modelFilter = btn.dataset.filter || "all";
  renderModels();
});

function pickModel(r) {
  state.draftPick = r.own ? "own" : { family: r.family, model: r.model };
  loadContexts();
}

function loadCatalog() {
  state.catalogRows = currentOnlyRow() ? [currentOnlyRow()] : [];
  state.catalogReason = ""; state.unavailableModels = [];
  text("cfg-models-note", "Reading the model list\u2026");
  renderModels();
  call("catalog", state.preset).then((c) => {
    state.computer = c.computer || "";
    text("cfg-computer", c.available && c.computer ? "This PC: " + c.computer : "");
    state.unavailableModels = c.unavailable_models || [];
    if (c.available && c.gpus && c.gpus.length) {          // the catalog's own card reader knows
      state.hardware = Object.assign({}, state.hardware || {}, { gpus: c.gpus });   // cards the shared reader missed
      renderCards(state.hardware);
      if (state.view === "pc") renderPC();
    }
    if (c.available) {
      state.catalogRows = c.rows; state.catalogReason = "";
      if (!state.draftPick && !state.presetInfo) {           // a fresh draft starts on the recommendation
        const rec = c.rows.find((r) => r.recommended && !r.own) || c.rows.find((r) => !r.own);
        if (rec) { state.draftPick = { family: rec.family, model: rec.model }; renderModels(); }
      }
    }
    else { state.catalogRows = currentOnlyRow() ? [currentOnlyRow()] : []; state.catalogReason = c.reason || ""; }
    renderModels();
    loadContexts();
  }).catch((err) => {
    state.computer = ""; text("cfg-computer", ""); state.unavailableModels = [];
    state.catalogRows = currentOnlyRow() ? [currentOnlyRow()] : [];
    state.catalogReason = "The model list could not be read: " + err.message;
    renderModels(); loadContexts();
  });
}

/* ------------------------------------------------------------------ the context chips */

function loadContexts() {
  const pick = state.draftPick && state.draftPick !== "own" ? state.draftPick : null;
  call("contexts", pick ? pick.family : null, pick ? pick.model : null).then((c) => {
    state.contexts = c;
    renderChips(); schedulePlan();
  }).catch((err) => {
    state.contexts = { available: false, reason: "The context sizes could not be read: " + err.message, sizes: [], recommended: null };
    renderChips(); schedulePlan();
  });
}

function renderChips() {
  const box = $("cfg-contexts"); box.replaceChildren();
  const c = state.contexts;
  if (!c || !c.sizes || !c.sizes.length) {
    text("cfg-context-note", (c && c.reason) || "Choose a model to see the context sizes it was trained for.");
    return;
  }
  const chips = [{ tokens: null, label: "Auto", words: "the recommendation for this PC", recommended: false }].concat(c.sizes);
  if (state.draftContext != null && !c.sizes.some((s) => s.tokens === state.draftContext))
    chips.push({ tokens: state.draftContext, label: ctxLabel(state.draftContext), words: "", recommended: false });
  for (const s of chips) {
    const lab = document.createElement("label"); lab.className = "gx-chip";
    const input = document.createElement("input"); input.type = "radio"; input.name = "cfg-context-pick";
    input.value = s.tokens == null ? "" : String(s.tokens);
    input.checked = s.tokens == null ? state.draftContext == null : state.draftContext === s.tokens;
    input.addEventListener("change", () => { if (input.checked) { state.draftContext = s.tokens == null ? null : s.tokens; contextNote(); schedulePlan(); } });
    const span = document.createElement("span");
    const name = document.createElement("span"); name.textContent = s.label;
    span.append(name);
    if (s.recommended) { const r = document.createElement("span"); r.className = "rec"; r.textContent = "recommended"; span.append(r); }
    span.title = s.words || "";
    lab.append(input, span);
    box.append(lab);
  }
  contextNote();
}

function contextNote() {
  const c = state.contexts;
  if (state.draftContext == null) {
    const rec = c && c.recommended;
    const hit = rec != null && c.sizes ? c.sizes.find((s) => s.tokens === rec) : null;
    text("cfg-context-note", rec != null ? `Auto \u2014 the recommendation for this PC is ${ctxLabel(rec)}${hit && hit.words ? ` (${hit.words})` : ""}.`
      : "Auto \u2014 the recommendation for this PC.");
  } else {
    const hit = c && c.sizes ? c.sizes.find((s) => s.tokens === state.draftContext) : null;
    text("cfg-context-note", hit ? `${hit.label} \u00b7 ${hit.words}` : `${ctxLabel(state.draftContext)} tokens`);
  }
  const adv = $("cfg-context");
  if (document.activeElement !== adv) adv.value = state.draftContext == null ? "" : String(state.draftContext);
}

function fillDraft() {
  /* no preset yet: the form holds a draft until Save names it (the chooser and the strip work the same) */
  state.presetInfo = null;
  state.draftPick = null; state.draftContext = null; state.keyRemove = false;
  state.planKey = ""; state.stripPlan = null; state.planSeq++;
  text("cfg-name", "(new)");
  $("cfg-kv").value = ""; $("cfg-parallel").value = ""; $("cfg-draft").value = "";
  $("cfg-port").value = 8095; $("cfg-access").value = "local"; $("cfg-listen").value = "";
  $("cfg-listen-row").hidden = true;
  $("cfg-key").value = ""; text("cfg-key-note", "no key"); $("cfg-key-remove").hidden = true;
  $("cfg-extra").value = "";
  accessNote();
  resetModelFilters();
  if (state.hardware) renderCards(state.hardware);
  loadCatalog();
}

function fillConfig(p) {
  text("cfg-name", p.name);
  state.presetInfo = p;
  state.draftPick = p.model_path ? "own" : (p.family && p.model ? { family: p.family, model: p.model } : null);
  state.draftContext = p.context ?? null;
  state.keyRemove = false; state.planKey = ""; state.stripPlan = null; state.planSeq++;
  $("cfg-kv").value = p.kv ?? "";
  $("cfg-parallel").value = p.parallel ?? "";
  $("cfg-draft").value = p.drafting ?? "";
  $("cfg-port").value = p.port ?? 8095;
  $("cfg-access").value = p.access || "local";
  $("cfg-listen").value = p.listen || "";
  $("cfg-listen-row").hidden = $("cfg-access").value !== "address";
  $("cfg-key").value = "";
  text("cfg-key-note", p.api_key === "set" ? "a key is set" : "no key");
  $("cfg-key-remove").hidden = p.api_key !== "set";
  $("cfg-extra").value = Object.entries(p.extra || {}).map(([k, v]) => `${k}=${v}`).join("\n");
  accessNote();
  resetModelFilters();
  if (state.hardware) renderCards(state.hardware);
  loadCatalog();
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
  $("cfg-listen-row").hidden = $("cfg-access").value !== "address"; accessNote(); schedulePlan();
});
$("cfg-key-remove").addEventListener("click", () => {
  state.keyRemove = true;
  $("cfg-key").value = "";
  text("cfg-key-note", "the saved key is removed when you save");
  schedulePlan();
});
$("cfg-context").addEventListener("input", () => {
  const n = parseInt($("cfg-context").value, 10);
  const v = isFinite(n) && n >= 1024 ? n : null;
  if (v !== state.draftContext) { state.draftContext = v; renderChips(); schedulePlan(); }
});
for (const id of ["cfg-kv", "cfg-draft", "cfg-parallel", "cfg-port", "cfg-listen", "cfg-extra"]) {
  $(id).addEventListener("input", schedulePlan);
  $(id).addEventListener("change", schedulePlan);
}

/* ------------------------------------------------------------------ the choices, saved */

function collectPatch() {
  const int = (v) => { const n = parseInt(v, 10); return isFinite(n) ? n : null; };
  const patch = {
    context: state.draftContext, kv: $("cfg-kv").value || null,
    parallel: int($("cfg-parallel").value), drafting: $("cfg-draft").value || null,
    gpus: $("cfg-gpus-auto").checked ? null
      : [...document.querySelectorAll("#cfg-cards input:checked")].map((cb) => parseInt(cb.dataset.index, 10)),
    port: int($("cfg-port").value) || 8095, access: $("cfg-access").value,
    listen: $("cfg-access").value === "address" ? ($("cfg-listen").value || null) : null,
    extra: {},
  };
  if (state.draftPick && state.draftPick !== "own") {
    patch.family = state.draftPick.family;
    patch.model = state.draftPick.model;
    patch.model_path = null;                  // a catalog model replaces the own-files path
  }
  if ($("cfg-key").value.trim()) patch.api_key = $("cfg-key").value.trim();
  else if (state.keyRemove) patch.api_key = null;
  for (const line of $("cfg-extra").value.split("\n")) {
    const i = line.indexOf("=");
    if (i > 0) patch.extra[line.slice(0, i).trim()] = line.slice(i + 1).trim();
  }
  return patch;
}

function suggestedName() {
  const pick = state.draftPick && state.draftPick !== "own" ? state.draftPick.model : "";
  return pick ? `${pick}${state.draftContext ? " " + ctxLabel(state.draftContext) : ""}` : "New preset";
}

$("cfg-form").addEventListener("submit", (e) => {
  e.preventDefault();
  const finish = (name) => call("save_preset", name, collectPatch()).then(() => {
    text("cfg-msg", "Saved. The next start uses these choices.");
    state.keyRemove = false;
    setTimeout(() => text("cfg-msg", ""), 4000);
    return selectPreset(name);
  }).catch((err) => text("cfg-msg", "The preset could not be saved: " + err.message));
  if (state.preset) return finish(state.preset);
  ask({ title: "Name this preset", text: "The choices on this form are saved under the name you type.",
        input: true, value: suggestedName(), ok: "Save" })
    .then((name) => { if (name) finish(name); });
});

/* ------------------------------------------------------------------ the consequence strip */

function schedulePlan() {
  if (state.view !== "config") return;
  clearTimeout(state.planTimer);
  state.planTimer = setTimeout(runStripPlan, 400);
}

function runStripPlan() {
  if (state.view !== "config") return;
  const patch = collectPatch();
  const key = JSON.stringify(patch);
  if (key === state.planKey) return;
  state.planKey = key;
  if (!state.stripPlan) {                                   // the first plan takes a moment: say so
    const span = document.createElement("span");
    span.textContent = "Working out what a start would do\u2026";
    $("strip-lines").replaceChildren(span);
  }
  const seq = ++state.planSeq;
  call("plan_choices", state.preset || null, patch).then((p) => {
    if (seq === state.planSeq) renderStrip(p);
  }).catch((err) => {
    if (seq === state.planSeq) renderStrip({ blocked: { text: "The plan could not be checked: " + err.message, next: "" } });
  });
}

function renderStrip(p) {
  state.stripPlan = p || null;
  const rows = [];
  const blocked = p && p.blocked;
  if (blocked) {
    rows.push({ text: blocked.text, level: "err" });
    if (blocked.next) rows.push({ text: blocked.next, level: "" });
  }
  for (const e of ((p && p.events) || []).slice(-6)) if (e.text && e.stage !== "config") rows.push({ text: e.text, level: e.level });
  for (const w of ((p && p.warnings) || [])) rows.push({ text: w, level: "warn" });
  $("strip-lines").replaceChildren(...rows.map((r) => {
    const span = document.createElement("span");
    const t = r.text.toLowerCase();
    span.className = r.level === "warn" || t.includes("tight") ? "warn" : r.level === "error" ? "err"
      : (t.includes("fits:") || t.includes("recommended")) ? "good" : "";
    span.textContent = r.text;
    return span;
  }));
  const dl = p && p.download && typeof p.download.gb === "number" ? p.download : null;
  text("strip-note", dl && dl.gb >= 0.05 ? `A start downloads about ${Math.round(dl.gb)} GB.` : "");
  updateStripStart();
}

function updateStripStart() {
  const btn = $("cfg-start");
  if (!btn) return;
  const shown = state.lastEngineState;
  btn.classList.remove("st-btn--primary", "st-btn--secondary", "st-btn--danger-outline");
  const dl = state.view === "config" && state.stripPlan && state.stripPlan.download
    && state.stripPlan.download.gb >= 0.05 ? state.stripPlan.download : null;
  if (shown === "running" || shown === "ready") { btn.classList.add("st-btn--danger-outline"); text("cfg-start", "Stop the engine"); }
  else if (shown === "starting") { btn.classList.add("st-btn--secondary"); text("cfg-start", "Cancel the start"); }
  else if (dl) { btn.classList.add("st-btn--primary"); text("cfg-start", `Download ~${Math.round(dl.gb)} GB and start`); }
  else { btn.classList.add("st-btn--primary"); text("cfg-start", shown === "failed" ? "Try again" : "Start the engine"); }
}

/* ------------------------------------------------------------------ preset actions */

function selectPreset(name) {
  state.preset = name; localStorage.setItem("gui.preset", name);
  state.server = null; state.speedHistory = []; state.lastEngineState = null;
  return refreshPresets(true).then(loadConfig);
}

function askName(title, body, value) {
  return ask({ title, text: body, input: true, value: value || "", ok: "Save" });
}

function closeMenu() { const m = $("cfg-menu"); if (m) m.open = false; }
document.addEventListener("click", (e) => {
  const m = $("cfg-menu");
  if (m && m.open && !m.contains(e.target)) m.open = false;
});

$("cfg-new").addEventListener("click", () => {
  closeMenu();
  askName("New preset", "A name for the new preset. It starts with the choices on this form, without the API key.", "")
    .then((name) => {
      if (!name) return;
      const patch = collectPatch();
      delete patch.api_key;
      call("save_preset", name, patch).then(() => selectPreset(name))
        .catch((err) => text("cfg-msg", "The preset could not be saved: " + err.message));
    });
});
$("cfg-copy").addEventListener("click", () => {
  closeMenu();
  if (!state.preset) return text("cfg-msg", "There is no preset to copy yet. Save this draft first.");
  askName("Duplicate the preset", `A name for the copy of "${state.preset}". Its API key comes along.`, (state.preset || "") + " copy")
    .then((name) => {
      if (!name) return;
      call("presets_copy", state.preset, name).then((r) => {
        if (r && r.ok === false) return text("cfg-msg", r.error || "The preset could not be copied.");
        return selectPreset(name);
      }).catch((err) => text("cfg-msg", "The preset could not be copied: " + err.message));
    });
});
$("cfg-rename").addEventListener("click", () => {
  closeMenu();
  if (!state.preset) return text("cfg-msg", "There is no preset to rename yet. Save this draft first.");
  askName("Rename the preset", "The new name; the choices stay as they are.", state.preset || "")
    .then((name) => {
      if (!name || name === state.preset) return;
      call("presets_rename", state.preset, name).then((r) => {
        if (r && r.ok === false) return text("cfg-msg", r.error || "The preset could not be renamed.");
        return selectPreset(name);
      }).catch((err) => text("cfg-msg", "The preset could not be renamed: " + err.message));
    });
});
$("cfg-delete").addEventListener("click", () => {
  closeMenu();
  if (!state.preset) return text("cfg-msg", "There is no preset to delete yet.");
  ask({ title: "Delete the preset?", text: `"${state.preset}" and its choices are removed. The engine and the model files are not touched.`,
        ok: "Delete", danger: true })
    .then((yes) => {
      if (!yes) return;
      call("presets_delete", state.preset).then((r) => {
        if (r && r.ok === false) return text("cfg-msg", r.error || "The preset could not be deleted.");
        state.preset = ""; localStorage.setItem("gui.preset", "");
        return refreshPresets(true).then(() => { if (!state.preset) fillDraft(); else loadConfig(); });
      }).catch((err) => text("cfg-msg", "The preset could not be deleted: " + err.message));
    });
});

/* ------------------------------------------------------------------ the question card */

function ask(opts) {
  return new Promise((resolve) => {
    const box = $("ask"), ok = $("ask-ok"), input = $("ask-input");
    $("ask-title").textContent = opts.title || "";
    $("ask-text").textContent = opts.text || "";
    input.hidden = !opts.input;
    input.value = opts.value || "";
    ok.textContent = opts.ok || "OK";
    ok.classList.remove("st-btn--primary", "st-btn--danger");
    ok.classList.add(opts.danger ? "st-btn--danger" : "st-btn--primary");
    box.hidden = false;
    (opts.input ? input : ok).focus();
    if (opts.input && input.value) input.select();
    const done = (val) => {
      box.hidden = true;
      document.removeEventListener("keydown", onKey, true);
      ok.removeEventListener("click", onOk);
      $("ask-cancel").removeEventListener("click", onCancel);
      resolve(val);
    };
    const onOk = () => done(opts.input ? input.value.trim() : true);
    const onCancel = () => done(null);
    const onKey = (e) => {
      if (e.key === "Escape") { e.stopPropagation(); done(null); }
      else if (e.key === "Enter") { e.preventDefault(); e.stopPropagation(); onOk(); }
    };
    document.addEventListener("keydown", onKey, true);
    ok.addEventListener("click", onOk);
    $("ask-cancel").addEventListener("click", onCancel);
  });
}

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
function primaryAction(preset) {
  const shown = state.lastEngineState;
  if (shown === "running" || shown === "ready" || shown === "starting") {
    if (!preset) return;
    if (shown === "running" || shown === "ready") {
      const inFlight = state.server && state.server.status && state.server.status.activity
        ? state.server.status.activity.in_flight : 0;
      const doStop = () => call("stop", preset).catch((err) => text("gx-status-line", "The engine could not be stopped: " + err.message));
      if (inFlight > 0) ask({ title: "Stop the engine?", text: `A request is still running (${inFlight}).`, ok: "Stop anyway", danger: true })
        .then((yes) => { if (yes) doStop(); });
      else doStop();
    } else call("stop", preset).catch(() => {});
  } else {
    const dl = state.view === "config" && state.stripPlan && state.stripPlan.download
      && state.stripPlan.download.gb >= 0.05 ? state.stripPlan.download : null;
    const go = (name) => call("start", name).then((r) => {
      if (!r.ok) text("gx-status-line", r.error || "The start did not begin.");
    }).catch((err) => text("gx-status-line", "The start did not begin: " + err.message));
    const begin = (name) => {
      if (dl) ask({ title: `Download about ${Math.round(dl.gb)} GB?`,
                    text: (dl.text || "This model is not on this computer yet.") + " An interrupted download continues where it stopped.",
                    ok: "Download and start" })
        .then((yes) => { if (yes) go(name); });
      else go(name);
    };
    if (preset) return begin(preset);
    ask({ title: "Name this preset", text: "The choices on this form are saved under the name you type, then the start begins.",
          input: true, value: suggestedName(), ok: "Save and start" })
      .then((name) => {
        if (!name) return null;
        const patch = collectPatch();
        delete patch.api_key;
        return call("save_preset", name, patch).then(() => selectPreset(name)).then(() => name);
      })
      .then((name) => { if (name) begin(name); });
  }
}
$("go").addEventListener("click", () => primaryAction(state.preset));
$("cfg-start").addEventListener("click", () => primaryAction(state.preset));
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
$("preset-select").addEventListener("change", (e) => selectPreset(e.target.value));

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
