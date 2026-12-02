# Product

<!-- impeccable:product-schema 1 -->

## Platform

web

## Users

Primary users: non-technical PC owners who installed PolyStrata on their own machine (Windows, Linux, or a Mac). They open the engine cockpit to get the model running and keep it healthy — they did not write code, they do not live in a terminal, and plain words decide whether they succeed. Power users exist (they tune via an Advanced pane and the Terminal) but are not the design target.

## Product Purpose

PolyStrata runs large mixture-of-experts models on a normal PC: one NVIDIA or AMD graphics card (or Apple Silicon) plus system RAM. The engine streams expert weights between VRAM and RAM while the model answers, so a model that could never fit in the graphics card's memory runs locally. The desktop cockpit is the control surface for this: configure how the engine runs, start and stop it, and watch it work. Success: a first-time user goes from "not running" to "serving" — and stops it again — without opening a terminal, and when something fails they can read what happened and what to do next.

## Positioning

Runs a model too big for the graphics card by juggling its experts between VRAM and system RAM at usable speed, on the user's own hardware, with no cloud. The visible proof is the engine's own machinery: fit verdicts computed from the real hardware, honest load progress, live tokens-per-second, and memory gauges that show the juggling working.

## Operating Context

- Install via `START-HERE.bat` (Windows) or `./setup.sh` (Linux/Mac) from a git clone or source zip; setup picks the model by RAM and the engine by GPU.
- The Python server (`terminal/serve/`) serves an OpenAI- and Anthropic-compatible API on `127.0.0.1:8095` plus the existing web UI (Monitor, Requests, Experts, Images, About).
- Chat happens in Linger (recommended app) or any OpenAI-compatible client — PolyStrata itself ships no chat.
- The Terminal (`strata.py`) drives setup, `strata launch` (interactive wizard), and Control; the launch runner already speaks staged, human-phrased progress events.
- Engine configs live as JSON profiles (`layout.config_path`): exe, args, gpu list, env, user overrides.
- Updates arrive through the packaged update feed (`tools/packaging/UPDATES.md`).
- Every merge from the Strata project drops its desktop app and the web Chat; `tools/test_dropped_paths.py` fails if they return.

## Capabilities and Constraints

- **Real control surface (reuse, do not re-implement):** `strata_control.runtime` start/stop/status per profile with owner/lease recovery states; launch `Runner` with `emit_cb(Event(stage, text, pct, level))` progress; `strata_control.gpu_fit` fit verdicts (needs-vs-available GB); server HTTP API (`/v1/status`, `/api/requests`) for live monitoring.
- **Shell decision (confirmed):** the desktop GUI is a pywebview window (new Python dependency, packaged via `tools/packaging`) hosting hand-written HTML/CSS/JS from `terminal/gui/web/` — same no-build-step style as `terminal/serve/web/`. The GUI lives in `terminal/gui/`, never `app/`.
- **Lifecycle ownership:** the GUI drives the engine only through `strata_control.runtime` (the same path the CLI uses) and reads live data from the server's HTTP API once it is up.
- **Security:** the server stays on `127.0.0.1` unless the user explicitly enables LAN access with an API key; the UI warns when exposure is widened.
- **v1 breadth (confirmed):** four surfaces — Run, Configure, Monitor, This PC. No chat, no download manager in v1: a start of a model that is not downloaded yet asks first with the launch wizard's own download question (what, how many GB, interrupted downloads continue); choosing a model in Configure says the size and the fit words, and the download itself stays the start flow's.
- **Doc style (binding):** plain words, short sentences, non-technical users first; measured numbers say what they were measured on; no claim without a measurement.
- **Undecided:** packaging entry point (shortcut name, START-HERE integration); whether the Monitor surface embeds the server page or re-renders its API.

## Brand Commitments

- One product identity across web and desktop: the existing PolyStrata web token system (`terminal/serve/web/tokens.css`, Gainsty-derived; Outfit font, emerald accent, light/dark) is inherited, not reinvented. Confirmed with the user.
- Honest engineering voice: the UI states what is measured, never what is hoped; failures explain themselves in plain words with one next action.

## Evidence on Hand

- Real state sources: `strata_control.runtime.status` (ready/starting/running/stopped/stale/failed), launch `Runner` staged events, `strata_control.gpu_fit` verdicts, `/v1/status`, `/api/requests`, engine logs.
- Real measured results: community benchmark runs under `docs/bench-results/` (hardware, date, and settings recorded per run); setup and Terminal tests that run without a GPU.
- Absences future work must not fabricate: no testimonials, no pricing, no invented benchmark numbers. Every on-screen figure must trace to a real source named in the docs.

## Product Principles

- The engine's state is the product: every view knows whether it is running, and the primary control changes meaning with the state.
- Plain words over jargon; the translation from engine log to human sentence is the interface's job.
- Reuse the real machinery (runtime, fit, runner events) — the GUI is a window onto the same truth the CLI sees, never a second opinion.
- Never show a number that cannot be traced to a measurement.
- Default to safety: loopback-only serving, confirm destructive actions, recover rather than strand.

## Accessibility & Inclusion

Follow the web UI's existing accessibility patterns: semantic tabs/buttons with ARIA roles and labels, live regions for state changes (`role="status"`), visible focus, 4.5:1 minimum text contrast in both themes, and full keyboard operation. Light and dark themes are equal citizens.
