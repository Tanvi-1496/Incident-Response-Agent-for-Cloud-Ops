# AEGIS Design System — "Obsidian & Ivory"

Status: **v1.0 (Phase 2)**. Source of truth for tokens: `frontend/src/styles/tokens.css`. This document explains *why*; the CSS defines *what*.

## 1. Brand

| Element | Specification |
|---|---|
| Name | **AEGIS** — always upper case in the wordmark, "Aegis" acceptable in running prose |
| Tagline | *From infrastructure anomalies to intelligent, evidence-backed resolution.* |
| Short line | *Proof, not prose.* |
| Logo mark | Monoline open chevron (an "A" without a crossbar), 1.75 px stroke at 24 px. The crossbar is replaced by a seismograph trace in `--signal`: flat, one spike, flat. Implemented as `frontend/src/components/brand/Logo.tsx` and `frontend/public/favicon.svg`. |
| Wordmark | `AEGIS` in IBM Plex Mono Medium, letter-spacing `0.12em` |
| Clear space | Height of the chevron's apex on every side |
| Do not | Add shields, brains, sparkles, gradients, glows, or recolour the trace in anything but `--signal` |

**Voice.** Precise, calm, candid about uncertainty. We write "Confidence 0.62 — two tests inconclusive", never "AI is confident!". Labels use sentence case. Machine identifiers (`INC-0142`, `EV-031`) are always mono.

## 2. Colour

### 2.1 Neutral ramp (warm, faintly olive)

| Token | Hex | Use |
|---|---|---|
| `--canvas` | `#0E0F0C` | Application background |
| `--surface-1` | `#161712` | Panels |
| `--surface-2` | `#1E201A` | Raised panels, table headers, selected rows |
| `--surface-3` | `#272A22` | Popovers, hover state |
| `--line` | `#3A3D33` | Decorative hairlines |
| `--line-strong` | `#666A5B` | Control borders (≥ 3:1 non-text contrast) |
| `--ink` | `#EDE8DA` | Primary text |
| `--ink-2` | `#B8B3A2` | Secondary text |
| `--ink-3` | `#8C8878` | Metadata; **never on `--surface-3`** |

### 2.2 Signal colours (semantic only)

| Token | Hex | Meaning | Glyph |
|---|---|---|---|
| `--signal` | `#C8F25A` | AEGIS is acting (agent running, in progress, focus ring) | `◐` (animated) |
| `--copper` | `#D08A5C` | A change happened (deploy, config, scale) | `◇` |
| `--healthy` | `#6CC08C` | Healthy / passed | `●` |
| `--warning` | `#E6AE45` | Degraded / warning | `▲` |
| `--critical` | `#F2683F` | Critical / failed / refuted | `◆` |
| `--info` | `#93B8B2` | Informational | `■` |
| `--resolved` | `#A7B29A` | Finished, resolved | `✓` |

Each signal colour has a `-dim` companion (same hue at ~14 % opacity over canvas) for fills behind text, e.g. `--critical-dim`. Text on a dim fill always uses the full-strength colour or `--ink`.

Rules:
1. Colour is never the only carrier of meaning; glyph and label accompany it.
2. `--signal` is reserved for machine activity. Primary buttons are **ivory** (`--ink` fill, `--canvas` text).
3. Severity mapping: SEV1 `--critical`, SEV2 `--critical` outline, SEV3 `--warning`, SEV4 `--info`.
4. Charts: series colours come from the neutral ramp (`--ink-2`, `--ink-3`) plus at most one signal colour for the series under discussion. Anomaly bands use a `--signal` hatch at 18 % opacity; change markers are `--copper` diamonds.

### 2.3 Paper mode

Used only for postmortems, reports and print (`[data-theme="paper"]`).

| Token | Hex | Contrast on paper |
|---|---|---|
| `--canvas` | `#F4F0E6` | — |
| `--ink` | `#1A1B16` | 15.2:1 |
| `--ink-2` | `#4A4A40` | 7.9:1 |
| `--critical` | `#B23A16` | 5.3:1 |
| `--healthy` | `#2F6B45` | 5.6:1 |
| `--warning` | `#8A5A00` | 5.2:1 |

## 3. Typography

| Role | Family | Weights | Notes |
|---|---|---|---|
| UI | IBM Plex Sans | 400, 500, 600 | Default 13 px / 20 px |
| Data | IBM Plex Mono | 400, 500 | `font-variant-numeric: tabular-nums` everywhere numbers align |
| Editorial | Instrument Serif | 400 (+ italic) | ≥ 28 px only: page titles, incident titles, report headings |

Fonts are self-hosted through `@fontsource` packages: no third-party font CDN, works offline, no tracking requests.

| Token | Size / line height | Use |
|---|---|---|
| `text-micro` | 11 / 16, mono, upper case, `0.06em` | Section labels, column headers |
| `text-xs` | 12 / 16 | Metadata |
| `text-sm` | 13 / 20 | Default UI |
| `text-base` | 14 / 20 | Body in reading contexts |
| `text-lg` | 16 / 24 | Panel titles |
| `text-xl` | 20 / 28 | Sub-headings |
| `display-sm` | 28 / 32 serif | Page titles |
| `display-md` | 40 / 44 serif | Incident title in workspace |
| `display-lg` | 56 / 60 serif | Landing only |

## 4. Space, shape, elevation

* Spacing scale (px): 0, 2, 4, 8, 12, 16, 20, 24, 32, 40, 48, 64.
* Radii: `--radius-xs` 2 px (chips, inputs, buttons), `--radius-sm` 4 px (panels, dialogs). Status dots are the only circles.
* Elevation is expressed by surface tone + hairline. A single shadow (`--shadow-pop`) is used for popovers, menus and dialogs.
* Hit targets ≥ 32 px in dense tables, ≥ 40 px elsewhere (WCAG 2.2 target size minimum is 24 px).

## 5. Motion

| Token | Value | Use |
|---|---|---|
| `--dur-1` | 120 ms | Hover, press |
| `--dur-2` | 200 ms | Panels, popovers |
| `--dur-3` | 360 ms | State transitions (hypothesis refuted, lifecycle step) |
| `--ease-out` | `cubic-bezier(.2,.7,.2,1)` | Entering |
| `--ease-in` | `cubic-bezier(.4,0,1,1)` | Leaving |

Motion explains change and is never decorative. Under `prefers-reduced-motion: reduce`, transitions become opacity-only at 0 ms–120 ms and the `◐` spinner becomes a static glyph with the text "running".

## 6. Components

Implemented in `frontend/src/components/ui/`. Every component has a unit test and is shown on the `/design` gallery page.

| Component | Purpose | Key states / props |
|---|---|---|
| `Button` | Actions | `variant: primary (ivory) · secondary (outline) · ghost · danger`, `size: sm · md`, `loading`, `disabled`; never a no-op — disabled buttons explain why via tooltip |
| `IconButton` | Toolbar actions | Requires `label` (accessible name + tooltip) |
| `StatusGlyph` | State indicator | `status: healthy · warning · critical · info · running · resolved · unknown`; renders glyph + optional label |
| `SeverityBadge` | SEV1–SEV4 | Colour + text, mono |
| `LifecycleTrack` | Incident lifecycle progress | Highlights current state; failed/escalated branches |
| `Panel` | Container | `title`, `meta`, `actions`, `dense`; header uses `text-micro` |
| `Stat` | KPI | `value`, `unit`, `sampleSize` (shown, always), `delta`, `state: loading · empty · error` |
| `DataTable` | Tabular data | Sticky header, keyboard row navigation, empty and error rows |
| `Tabs` | Radix Tabs | Underline style, keyboard accessible |
| `Tooltip` | Radix Tooltip | 400 ms delay |
| `Dialog` | Radix Dialog | Focus trap, `Esc` closes, destructive dialogs require typed confirmation |
| `Toast` | Background notifications | `tone`, auto-dismiss 6 s except errors; live region `polite` |
| `Skeleton` | Loading | Matches final layout dimensions |
| `EmptyState` | No data | Says what will appear and why it isn't here yet, with a real next action |
| `ErrorState` | Failure | Message, correlation ID, retry |
| `Kbd` | Shortcut hint | Mono |
| `CommandPalette` | `Ctrl+K` | Navigation + actions (cmdk) |
| `ModeBanner` | Data provenance | `LIVE`, `DEMO · SIMULATED WORKLOAD`, `REPLAY`, `OFFLINE REASONER` — always visible when not live |
| `EChart` | Chart wrapper | Theme from tokens, resize observer, synced crosshair groups |

## 7. Layout and navigation

* **App shell:** left rail (56 px collapsed / 232 px expanded, state persisted), top bar (48 px), incident ribbon (32 px, only when active SEV1/2 incidents exist), content.
* **Rail groups:** *Operate* — Command Center, Live Incidents, Approvals · *Investigate* — Workspace, RCA Explorer, Agents, Topology, Metrics, Logs · *Learn* — History, Knowledge, Analytics · *Govern* — Settings & Policies.
* **Grid:** 12 columns, 16 px gutters, 24 px page padding (16 px below 1024 px), max width 1600 px except the Workspace, which is full-bleed.
* **Breakpoints:** `sm` 640, `md` 1024, `lg` 1440, `xl` 1920.
* Below 1024 px the rail becomes a drawer opened from the top bar.

## 8. Interaction patterns

* `Ctrl+K` command palette; `g` then a letter for navigation (`g i` incidents, `g a` approvals); `?` opens the shortcut sheet.
* Approve/reject are never single-key actions; HIGH-risk approvals require typing the target name.
* Optimistic updates only for non-destructive actions (acknowledge, assign).
* Live data arrives through one SSE connection per tab; a connection indicator in the top bar shows `live`, `reconnecting`, `offline`.
* Every list has designed loading, empty and error states.
* Data provenance is always explicit: the `ModeBanner` and per-panel source labels show whether data is live, demo, replayed or produced by the offline reasoner.

## 9. Accessibility checklist

WCAG 2.2 AA contrast (verified figures in the blueprint §7.3) · visible focus ring (`--signal`, 2 px, 2 px offset) · all icons labelled or `aria-hidden` · charts paired with a data table toggle · live regions for incident and agent updates · reduced motion honoured · axe-core checks in unit tests.
