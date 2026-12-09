# ADR-0002: LangGraph for agent orchestration

**Status:** Accepted

**Context.** The investigation is a stateful workflow with parallel branches, bounded loops, human approval pauses that can last minutes, and a need to survive worker crashes.

**Decision.** Use LangGraph with a typed shared state, `Send` fan-out for parallel investigation, `interrupt()` for human-in-the-loop, and the PostgreSQL checkpointer keyed by incident ID. LangChain is used only for model adapters.

**Alternatives considered.** A hand-written asyncio state machine (full control, but re-implements checkpointing and interrupts); CrewAI / AutoGen (role-play conversation abstractions fit poorly with a deterministic, auditable pipeline); Temporal (excellent durability, but a heavy extra service for a single-developer project).

**Consequences.** Checkpoint history enables the Replay Studio. We depend on a fast-moving library, so versions are pinned and LangGraph is kept behind the `orchestration` package boundary.
