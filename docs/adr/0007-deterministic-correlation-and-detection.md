# ADR-0007: Deterministic correlation and non-LLM anomaly detection

**Status:** Accepted

**Context.** The brief lists a Correlation Agent and asks for ML-based anomaly detection without claiming an LLM detects anomalies.

**Decision.** Correlation (temporal alignment, topology traversal, change proximity, before/after statistical tests) is a deterministic engine node in the graph. Anomaly detection lives in the **Sentinel** service using statistical baselines (robust z-score, EWMA, STL seasonal baseline), change-point detection and Isolation Forest, tracked in MLflow. LLMs are used where language reasoning or judgement adds value: classification of free text, hypothesis generation, falsification-test design, explanation and reporting.

**Consequences.** Correlation and detection are unit-testable and reproducible; LLM cost and nondeterminism are confined to fewer steps; the system's claims about what "AI" does are accurate.
