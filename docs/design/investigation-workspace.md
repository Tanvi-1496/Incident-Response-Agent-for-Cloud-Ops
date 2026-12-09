# Incident Investigation Workspace — Signature Screen Specification

Route: `/incidents/:key` (for example `/incidents/INC-0007`). This is the screen AEGIS is judged by. It must feel like watching a careful engineering team work, and every pixel of data on it must come from the API.

## 1. Purpose

Answer, in order of urgency:

1. **What is happening and how bad is it?** (header)
2. **What is AEGIS doing right now?** (Squad)
3. **What does the telemetry show, and what changed?** (Seismograph)
4. **What do we believe caused it, and how hard did we try to disprove it?** (Tribunal)
5. **What evidence backs each claim, and can I re-run it?** (Evidence Ledger)
6. **What should we do, how risky is it, and do I approve?** (Remediation Docket)

## 2. Layout

```
┌ Header ───────────────────────────────────────────────────────────────────────┐
│ INC-0007 ◆ SEV2  orders: elevated 5xx rate             [Acknowledge] [⋯]      │
│ LifecycleTrack: DETECTED ▸ TRIAGED ▸ INVESTIGATING ▸ RCA ▸ PROPOSED ▸ …        │
│ service orders · ns meridian · detected 14:03:12 · MTTD 00:41 · owner — ·      │
│ budget 31 204 / 60 000 tokens · mode DEMO · SIMULATED WORKLOAD                 │
├ Squad (300) ─┬ Centre (fluid) ──────────────────────────┬ Rail (380) ─────────┤
│ agent lanes  │ Seismograph: stacked synced charts        │ Tabs: Ledger │ Docket│
│ + live tool  │ ─────────────────────────────────────────│                      │
│   call feed  │ Tribunal: hypotheses + falsification tests│                      │
│              │ ─────────────────────────────────────────│                      │
│              │ Timeline: incident events (virtualised)   │                      │
└──────────────┴───────────────────────────────────────────┴──────────────────────┘
```

Responsive: ≥ 1440 px three columns. 1024–1439 px: Squad collapses to a 56 px strip of agent glyphs (expand on click); the right rail stays. < 1024 px: single column with tabs *Overview · Squad · Evidence · Tribunal · Actions*.

## 3. Zones and their data sources

| Zone | Content | API | Live updates (SSE event types) |
|---|---|---|---|
| Header | key, severity, title, status, service, namespace, timestamps, owner, token budget, mode | `GET /api/v1/incidents/{key}` | `incident.updated`, `incident.state_changed` |
| Squad | one lane per agent: glyph, status, current step, duration, tokens, retries; below, a live feed of tool calls | `GET /api/v1/incidents/{key}/agent-runs` | `agent.started`, `agent.finished`, `agent.failed`, `tool.called` |
| Seismograph | synced charts built **from metric evidence items** (the chart is the evidence); copper change markers from change evidence; alert moment; anomaly bands from Sentinel evidence; log-density strip from log evidence | `GET /api/v1/incidents/{key}/evidence` | `evidence.added` |
| Tribunal | hypotheses ranked by confidence; per hypothesis: statement, component, confidence bar with prior→posterior, supporting / contradicting evidence chips, falsification tests with outcomes; refuted hypotheses collapse but remain | `GET /api/v1/incidents/{key}/hypotheses` | `hypothesis.proposed`, `test.completed`, `hypothesis.updated` |
| Timeline | ordered incident events with actor and payload summary | `GET /api/v1/incidents/{key}/events` | all of the above |
| Evidence Ledger | evidence list: ID, kind glyph, source, summary, query (mono, copyable), window, digest (first 12 hex), captured by; **Replay** re-executes and compares digests | `GET …/evidence`, `POST /api/v1/evidence/{id}/replay` | `evidence.added`, `evidence.replayed` |
| Remediation Docket | proposals: action, target, rationale, expected benefit, side effects, risk tier, RCI decomposition, pre-flight report, status; Approve/Reject (role-gated), typed confirmation for HIGH | `GET …/actions`, `POST /api/v1/actions/{id}/approve`, `POST …/reject` | `action.proposed`, `action.status_changed` |

## 4. States

| State | Behaviour |
|---|---|
| Loading | Skeletons shaped like each zone |
| Investigation not started | Squad lanes show `queued`; centre shows "Waiting for the investigation to start" with the queue position if known |
| In progress | `◐` animates on active lanes; new evidence slides into the Ledger (200 ms); tests resolve with a 360 ms colour transition |
| No hypotheses (escalated) | Tribunal shows the escalation reason and the evidence gathered, with a **Re-run investigation** action |
| Approval pending | Docket tab gets a badge; a toast is shown to users with approval rights |
| Resolved | Header turns `--resolved`; **Open postmortem** (paper mode) and **Open replay** become available |
| SSE disconnected | Top-bar indicator reads "reconnecting"; data stays visible with a "last updated" timestamp; resync on reconnect via `Last-Event-ID` |
| Error | `ErrorState` per zone with the correlation ID; other zones keep working |

## 5. Interactions

* Hover a chart → crosshair syncs across all seismograph panels and highlights timeline events within ±30 s.
* Click an evidence chip anywhere → Ledger scrolls to and highlights that item.
* Click a falsification test → shows its query, expectation, observed value and the evidence it produced.
* **Acknowledge** sets the owner to the current user (records MTTA).
* **Dissent** on a hypothesis or action ("This is wrong because…") is recorded as operator feedback and appears in the timeline.
* Keyboard: `[` and `]` move between hypotheses; `e` focuses the Ledger; `a` focuses the Docket (approval still requires a click and confirmation).

## 6. Honesty rules

* The mode (`LIVE`, `DEMO · SIMULATED WORKLOAD`, `REPLAY`, `OFFLINE REASONER`) is shown in the header and in the `ModeBanner`.
* Confidence is displayed to two decimals with the number of tests behind it; never as a percentage alone.
* "Correlated" and "survived falsification" are different labels and are never merged.
