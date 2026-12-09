# ADR-0010: Frontend architecture

**Status:** Accepted

**Context.** AEGIS needs a dense, real-time, accessible operations UI that is easy to run on Windows and builds reproducibly in CI.

**Decision.**
* **Vite + React 19 + TypeScript (strict)** single-page app; the dev server proxies `/api` to the backend so the browser sees one origin.
* **TypeScript is pinned to 6.0.x** because typescript-eslint 8.75 supports TypeScript `<6.1`; TypeScript 7 would break linting. Revisit when typescript-eslint adds support.
* **Tailwind CSS v4** with all design tokens declared in `@theme` (`src/styles/tokens.css`): one file generates utilities *and* CSS variables, so paper mode overrides tokens without a second stylesheet.
* **Radix primitives** (dialog, tabs, tooltip) wrapped in local components; **cmdk** for the command palette.
* **TanStack Query** for server state, **Zustand** for UI/session state, **React Router** (data router) for routing.
* **ECharts** via a tree-shaken core build; **React Flow + elkjs** for graphs.
* **Server events over fetch-based SSE** (not `EventSource`) so the bearer token travels in a header and `Last-Event-ID` resumption works.
* **Session token in `sessionStorage`**, cleared on tab close; the API client clears it on any 401.
* **Fonts self-hosted** through `@fontsource`; no runtime requests to third-party font CDNs.
* Pages that are not yet connected render `PlannedPage`, which names the API it will use, instead of sample numbers.

**Consequences.** Small, conventional stack that a reviewer recognises; strict typing; honest empty states. Bundle size needs route-level code splitting (done in Phase 11).
