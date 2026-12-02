---
name: PolyStrata
description: One product identity across the server's web page and the desktop engine cockpit; the engine's state is always visible.
colors:
  bg: "#f9fafb"
  surface: "#ffffff"
  surface-2: "#f7f7f7"
  line: "#dee5ee"
  line-soft: "#eeeeee"
  ink: "#221e1f"
  ink-soft: "#303030"
  ink-muted: "#6f6f6f"
  accent: "#10b981"
  accent-hover: "#0ea274"
  accent-ink: "#052e20"
  accent-tint: "#ecfdf5"
  accent-text: "#0a7e56"
  info: "#0f97ff"
  warn: "#e39b0b"
  danger: "#e0283f"
  code-bg: "#1b1f23"
  code-ink: "#e6e9ec"
  dark-bg: "#0e1113"
  dark-surface: "#161a1d"
typography:
  display:
    fontFamily: "Outfit, system-ui, sans-serif"
    fontSize: "40px"
    fontWeight: 900
    lineHeight: 1.1
    letterSpacing: "-0.02em"
  deck-title:
    fontFamily: "Outfit, system-ui, sans-serif"
    fontSize: "27px"
    fontWeight: 900
    lineHeight: 1.1
    letterSpacing: "-0.02em"
  stat:
    fontFamily: "Outfit, system-ui, sans-serif"
    fontSize: "26px"
    fontWeight: 900
    fontVariantNumeric: "tabular-nums"
  meter:
    fontFamily: "Outfit, system-ui, sans-serif"
    fontSize: "20px"
    fontWeight: 900
    fontVariantNumeric: "tabular-nums"
  lead:
    fontFamily: "Outfit, system-ui, sans-serif"
    fontSize: "18px"
    fontWeight: 700
  body:
    fontFamily: "Outfit, system-ui, sans-serif"
    fontSize: "16px"
    fontWeight: 400
    lineHeight: 1.55
  label:
    fontFamily: "Outfit, system-ui, sans-serif"
    fontSize: "12px"
    fontWeight: 700
    letterSpacing: "0.1em"
    textTransform: "uppercase"
  mono:
    fontFamily: "ui-monospace, Cascadia Code, Consolas, monospace"
    fontSize: "12px"
rounded:
  sm: "8px"
  control: "10px"
  md: "14px"
  lg: "20px"
  pill: "9999px"
  bar: "3px"
  thumb: "5px"
spacing:
  unit: "4px"
  tile: "14px 16px"
  card: "20px"
  grid-gap: "10px"
components:
  button-primary:
    backgroundColor: "{colors.accent}"
    textColor: "{colors.accent-ink}"
    rounded: "{rounded.sm}"
  button-danger-outline:
    backgroundColor: "{colors.surface}"
    textColor: "{colors.danger}"
    borderColor: "{colors.danger}"
    rounded: "{rounded.sm}"
  card:
    backgroundColor: "{colors.surface}"
    borderColor: "{colors.line}"
    rounded: "{rounded.md}"
  pill-state:
    backgroundColor: "{colors.accent-tint}"
    textColor: "{colors.accent-text}"
    rounded: "{rounded.pill}"
---

# PolyStrata — DESIGN.md

The design system of PolyStrata's two faces: the server's web page (`terminal/serve/web/`) and the desktop engine cockpit (`terminal/gui/web/`). Derived from the Gainsty token system; light theme is the default, dark is an equal peer via `<html data-theme="dark">`.

## Overview

One identity, two surfaces. The engine's state is the product: every view knows whether it runs, and the primary control changes meaning with the state (Start → phased load with cancel → Stop). Plain words win over jargon; every number on screen traces to a measured source (`strata_control.runtime`, `gpu_fit`, the server's `/v1/status`). No build step: hand-written HTML/CSS/JS sharing `tokens.css` and `components.css`.

## Colors

Neutrals carry structure; the emerald accent does real jobs only (running state, primary action, progress, selection). State colors are fixed roles: `info` blue for in-progress, `warn` amber for degraded or warming, `danger` red for failure. Tints (`*-tint`) back badges and state surfaces; `*-text` variants are the darkened inks that keep 4.5:1 on light grounds. The code block (`#1b1f23` ground) stays dark in both themes. Light `--st-accent-ink` pairs dark ink on emerald (5.8:1), matching the dark theme's own pairing.

## Typography

One variable face, Outfit (self-hosted woff2, OFL). Voice scale: 27px/900 display for the engine's name and 26px/900 for stat numbers (always `tabular-nums`), 14px body, 12px/700/uppercase/0.1em labels, 12px mono for logs. Emphasis comes from weight and size, never italics or color alone.

## Layout

The cockpit is a 12-column tile grid with 10px gaps on a `#f9fafb` ground; the state tile spans 5 columns × 2 rows as the keystone, telemetry tiles fill the rest, requests and the plain-words log sit below, and the pre-start plan strip runs full-width at the fold. At ≤1160px the state tile keeps 8 columns; at ≤860px every tile takes the full width. The header (brand, tab bar, status pill, theme) is shared with the web page and never scrolls away.

## Elevation & Depth

Depth is quiet: `--st-sh-card` (layered 1-18px soft shadows) on cards and tabs, `--st-sh-pop` for menus. No neon glows; the only halo is the status dot's tint ring (`0 0 0 4px *-tint`), which carries the engine's state.

## Shapes

Radius 8px on controls, 10px on tab buttons and the log block, 14px on tiles, 20px on large cards, full pill for status. Progress bars are 8px rounded tracks on `--st-surface-2` with tone-colored fills. Hairline 1px borders in `--st-line`; no radius on the log's mono block corners beyond 10px.

## Components

The shared sheet (`components.css`) owns `st-btn` (primary/secondary/icon), `st-card`, `st-pill` (state dot), `st-tabs`/`st-tab`, `st-metric`, `st-progress` (tones), `st-table`, `st-badge`, `st-collapse`; the cockpit adds the deck's tiles, engine-state pill colors (`running` accent, `starting` info pulse, `stopped` muted, `failed` danger tint, `stale` warn tint), stage stepper, and log block. The authored moment: when the engine's state changes, the state tile's lines swap in place (160ms damped single-axis); the grid never moves, its fields flip. Icons are inline authored SVG, one stroke weight.

## Do's and Don'ts

Do state what is measured, and where it comes from; label warm-up as the cache filling, not a fault; keep plain words in copy and logs. Don't add chat surfaces (PolyStrata ships none; `app/` and the web Chat stay dropped), don't invent numbers or gradients, don't put a colored left border on cards or alerts, don't use system display faces as the display voice, and don't let the dark theme drift into an afterthought: both themes pass the same contrast bar (4.5:1 body, 3:1 large).
