# ADR-0003: Server-Sent Events for real-time updates

**Status:** Accepted

**Context.** The UI needs live incident, agent and approval updates. Client-to-server messages (approvals, acknowledgements) are infrequent and must be authenticated, audited requests anyway.

**Decision.** Use SSE (`text/event-stream`) for server-to-client streams, backed by Redis pub/sub so any API replica can serve any client. Client actions use ordinary REST POSTs. Events carry monotonically increasing IDs so clients resume with `Last-Event-ID` after reconnecting.

**Alternatives considered.** WebSockets (bidirectional, but we do not need it; harder through proxies and requires custom reconnection); polling (simple but wasteful and laggy).

**Consequences.** Simpler server and client; HTTP/2 removes the per-domain connection limit concern.
