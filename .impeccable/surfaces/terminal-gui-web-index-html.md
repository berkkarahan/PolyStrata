---
version: 1
slug: "terminal-gui-web-index-html"
primary_target: "terminal/gui/web/index.html"
related_targets: []
---

# Surface brief — Engine cockpit (terminal/gui/web/index.html)

**Scope and visitor mode:** the PolyStrata desktop cockpit's one page (pywebview window, 1440x900 first viewport). Operate.

**Audience, job, action, proof:** non-technical PC owners; job: get the engine running and keep it healthy without a terminal. Primary action: the state-morphing primary control (Start → phased load → Stop). Proof: real state from `runtime.status`, real progress from the launch `Runner`'s staged events, real fit verdicts from `gpu_fit`, live speed and requests from the server's HTTP API.

**Chosen direction:** Command deck (dealt lead, seed 3654f3ac…; sketch `.impeccable/mocks/decision/command-deck.html`, locked). Memorable moment: the state tile as the deck's keystone — the grid never moves, the engine's state cascades through its cells.

**Constraints:** inherited Gainsty-derived tokens (Outfit, emerald, light/dark); plain-words copy; every number traced to a real source; loopback-only unless the user widens access deliberately; never resurrect dropped paths.

**Unresolved:** packaging entry (shortcut, START-HERE integration); Monitor surface renders the server API rather than embedding the server page.

## Direction contract

THESIS: The cockpit is one dense command deck where the engine's state is the keystone tile and every other number answers it; it refuses the category default of a calm single-column status page that hides the machinery the product exists to show.

OWN-WORLD: Inherited PolyStrata web tokens — Outfit, emerald `#10b981` accent with info/warn/danger state colors on `#f9fafb` ground and white tiles with 1px `#dee5ee` hairlines and soft shadows; 14px radius cards, 4pt spacing, 10px uppercase letterspaced labels against 26-27px black display numbers; mono log voice. Dark theme equal, via `data-theme`.

STORY: The visitor reads in one glance whether the engine runs, how fast, and whether memory is healthy; understands that slower answers during warm-up are the cache filling, not a fault; and acts through one control that changes meaning with state.

FIRST VIEWPORT: Top bar 56px — brand, four tabs (Run active), status pill, theme control. Below, a 12-column grid: state tile spans 5 cols × 2 rows (model name 27px, uptime/address/context, tok/s sparkline, Stop + Configure actions); speed tile with recent-history bars (cols 6-8); graphics-memory tile with expert-cache note (cols 9-12, row 1); system-memory tile (cols 9-12, row 2); amber warming tile with 82% bar (cols 6-8, row 2); requests tile (cols 1-4, row 3); plain-words engine-log tile with the culprit line highlighted (cols 5-12, row 3). Primary action lives in the state tile.

FORM: Command deck, first of the ranked grounded list, dealt as the roll's lead (dealt indices 5, 2, 4; index 5 leads). SEED REFERENCE: seed:655172d7ca655941.

FINISH: unreviewed and undocumented is unfinished; this build ends with the finish review, the verdict, DESIGN.md, and every shipping raster carrying its provenance.

## Finish review (verdict)

**Pass.** The build matches the locked composition and the direction contract: 12-column command deck with the state tile as 5x2 keystone, telemetry tiles beside it, requests and plain-words log below, plan strip at the fold; primary control morphs with state (Start / Cancel the start / Stop the engine / Try again) and the header pill mirrors it on every tab; the authored state-change swap is the one motion. All owed states shipped and were verified against a mocked bridge in rendered captures (running light + dark, starting with stepper and progress, failed with plain-words reason and next action, not-set-up guidance, Configure, Monitor, This PC). The critique reference (the locked sketch) differs in three deliberate ways: primary buttons pair dark ink on emerald (light theme aligned with the dark theme for 5.8:1), metric labels are 12px (was 10px, for the 4.5:1 floor), and the plan strip hides while running or starting. The design detector reports zero findings. No shipping rasters: the build draws everything from code and live data; the round's spent decision sketches stay under `.impeccable/mocks/decision/` with their provenance in this brief's direction line.

Known debts, named: the cockpit page is English-only (the web app's `data-i18n` mechanism is not wired here yet); the packaging entry (START-HERE shortcut) is still open; the stale state's UI branch is tested at bridge level but not captured in a rendered shot.
