# ADR-0009: Record/replay LLM provider for tests and demos

**Status:** Accepted

**Context.** LLM outputs vary between calls, APIs have rate limits and costs, and live demos fail at the worst moment.

**Decision.** The LLM router includes a `replay` provider: in *record* mode it stores request hashes and responses; in *replay* mode it returns the recorded response for the same request hash and fails loudly on a miss. CI and offline demos use replay; benchmarks use live models over repeated runs.

**Consequences.** Deterministic tests and free CI. Recordings must be refreshed when prompts change; a stale-recording check runs in CI. Demos using replay are labelled as such in the UI.
