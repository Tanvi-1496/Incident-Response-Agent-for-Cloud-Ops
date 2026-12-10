# Proving Ground

The Proving Ground measures how well AEGIS investigates faults whose root cause is known in advance. It runs the
**production** investigation graph (triage → specialists → correlation → RCA → Hypothesis Tribunal → knowledge →
conclusion) and the **production** remediation planner on seeded synthetic telemetry, then scores the outcome
against ground truth. Nothing is executed: the planner only proposes actions.

## What runs

* **Catalogue:** `scenarios/proving-ground.yaml`. Each scenario names the faulty service and fault class, the
  services that call it, the alerts that fire (and in which order), an optional dependency topology, and the
  acceptable remediation actions (an empty list means "escalate: nothing in the catalogue fits").
* **Telemetry:** `aegis.proving.synth` generates deterministic, seeded metrics, logs, traces and build versions for
  the fault and serves them through the fixture telemetry backend. The data is synthetic and labelled as such
  everywhere; it is not taken from a real system.
* **Isolation:** every scenario runs in a separate *work* database whose name must end in `_proving` or `_test`
  (it is truncated before each scenario; the runner refuses any other name and refuses the main database) and a
  separate Redis database. Live incidents, the event stream and the approval queue are never touched. The
  knowledge corpus is read from the configured Qdrant.
* **LLM:** whichever provider is configured. Without a key AEGIS uses its deterministic heuristic provider; the
  report records the providers actually used, so a heuristic batch is never presented as an LLM result.

## What is scored

| Metric | Meaning |
|---|---|
| Root cause | AEGIS concluded (`root_cause_identified`) **and** the conclusion is right (service and fault class) |
| Leading | The top hypothesis is right, whether AEGIS concluded or escalated |
| Concluded | Share of scenarios where AEGIS concluded rather than escalated to a human |
| False | Conclusions that were wrong: the costly error, because they lead to the wrong action |
| Action | The first proposed action is acceptable for the fault (or nothing was proposed when nothing fits) |
| Brier | Mean squared error of the leading hypothesis' confidence against it being right (lower is better) |
| Misattributed | Any incident in the scenario that concluded a supported cause on the wrong service |

The **alert-only baseline** blames the first alerting service with that alert's most likely fault class and
always "concludes". It needs no telemetry and is the bar AEGIS has to clear.

## Running it

```bash
cd backend
# once: a work database next to the main one
docker exec aegis-postgres-1 psql -U aegis -d aegis -c "create database aegis_proving"
AEGIS_DATABASE_URL=postgresql+asyncpg://aegis:aegis@localhost:5432/aegis \
AEGIS_QDRANT_URL=http://localhost:6333 \
uv run aegis prove --catalogue ../scenarios/proving-ground.yaml \
  --work-db postgresql+asyncpg://aegis:aegis@localhost:5432/aegis_proving \
  --publish --markdown ../docs/evaluation/proving-ground.md
```

`--publish` stores the batch in the main database (`proving_runs`), where the **Proving Ground** page shows it;
`--only <id> …` runs a subset; `--json` writes the full report.

## Postmortem-to-Regression (blueprint F7)

A real incident becomes a scenario once a person has confirmed its root cause (the `confirm_root_cause` feedback, the
same gate as validated memory):

```bash
cd backend
uv run aegis freeze INC-0028 --out ../scenarios/regression      # refuses an unconfirmed incident
uv run aegis prove --catalogue ../scenarios/regression/regression-inc-0028/scenario.yaml \
  --work-db postgresql+asyncpg://aegis:aegis@localhost:5432/aegis_proving
```

`freeze` (`backend/src/aegis/proving/regression.py`) writes each telemetry result the investigation recorded in the
Evidence Ledger as a fixture. It uses the newest result per query; verification evidence is left out. Times are made
relative to the investigation's window end, later points are dropped, and the data is redacted again. It also writes
the non-remediation changes in the window, the firing alerts with their offsets from the onset, the topology, and
the **confirmed** root cause as ground truth, plus the actions that succeeded. The runner copies those fixtures
instead of synthesising telemetry. A query the original investigation did not make has no fixture and replays as an
empty, labelled result: nothing is invented.

Tested: `tests/unit/test_regression.py` (re-anchoring, redaction, newest result, path containment) and the
bad-deploy integration test, which investigates, confirms through the API, freezes, loads the scenario and replays
a frozen query. A live freeze needs a confirmed incident: none was confirmed in the development environment.

## Results and what they changed

2026-12-10: two scenarios added (`config-change-payments`, `error-burst-catalog`), so every fault class AEGIS can
conclude is exercised; the synthesizer now records a `config` change before a config-change onset. Both were
diagnosed correctly. Config change escalated at 57% confidence instead of proposing a rollback, and the error burst
got a read-only `collect_diagnostics` where the label expects no action. Both are open findings, not relabelled.

The latest report is [`docs/evaluation/proving-ground.md`](evaluation/proving-ground.md).

The first batch (2026-12-09) found a design gap: the RCA marked a hypothesis a *supported cause* only when its
evidence came from two different **kinds** (for example a metric and a log pattern). Faults whose signals are all
metrics (CPU saturation: CPU usage and latency) could therefore never be concluded, however clear the evidence;
five of eight scenarios escalated. Two distinct signals now count as independent when one of them directly measures
the fault's mechanism, and crash loops accept their start-up error logs as a signal. On the same scenarios:

| | Before | After |
|---|---|---|
| Concluded and correct | 38 % | 63 % |
| Leading hypothesis correct | (not measured) | 100 % |
| False conclusions | 0 | 0 |

The remaining escalations are deliberate: a memory leak with no user-visible effect yet (one signal), a latency
regression with no mechanism, and an outage of an external provider AEGIS may not act on.

## Limits

* Eight scenarios is a small sample: treat the percentages as indicative, not as precision.
* Synthetic telemetry is cleaner than production telemetry; the live Compose runs (`scripts/e2e/live-demo.mjs`)
  are the complementary, messier test.
* The scenarios were written by the same team that built the heuristics, so the numbers are optimistic.
