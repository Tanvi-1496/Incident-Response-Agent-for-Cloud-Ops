import { describe, expect, it, vi } from "vitest";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter } from "react-router";
import { useAuth } from "@/stores/auth";
import { KnowledgePage } from "./KnowledgePage";

const search = {
  mode: "hybrid",
  index: { documents: 9, chunks: 60, embedder: "hashing", reranker: null, store: "memory", collection: "c" },
  results: [{ doc_id: "rb-pool", chunk_id: "rb-pool#1", title: "Runbook: DB pool exhaustion", section: "Diagnosis", path: "runbooks/pool.md", kind: "runbook", score: 0.91, snippet: "Check pool in use vs size", synthetic: false, actions: ["rollout_restart"] }],
};
const doc = {
  id: "rb-pool", title: "Runbook: DB pool exhaustion", kind: "runbook", synthetic: false, services: ["inventory"], fault_classes: ["db_pool_exhaustion"],
  path: "runbooks/pool.md", actions: ["rollout_restart"], body: '## Diagnosis\n\nCheck the pool.\n\n<img src=x onerror="alert(1)">\n\n| a | b |\n|---|---|\n| 1 | 2 |',
};

const compiled = [
  {
    id: "rb-pool", path: "runbooks/pool.md", title: "Runbook: DB pool exhaustion", ok: true, fault_classes: ["db_pool_exhaustion"],
    services: ["inventory"], errors: [], notes: [],
    steps: [{ id: "restart", order: 1, action: "rollout_restart", params: {}, when: ["db_pool_exhaustion"], services: ["inventory"],
      why: "Releases leaked connections at once.", verify: ["db_pool_utilisation"], tier: "MEDIUM", required_role: "approver" }],
  },
  { id: "rb-bad", path: "runbooks/bad.md", title: "Broken runbook", ok: false, fault_classes: [], services: [], steps: [],
    errors: ["step 'x': 'kubectl_exec' is not an allowlisted action"], notes: [] },
];

function mockApi() {
  return vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
    const path = new URL(String(input), "http://x").pathname.replace("/api/v1", "");
    const body =
      path === "/knowledge/search" ? search
      : path === "/knowledge/documents/rb-pool" ? doc
      : path === "/knowledge/runbooks/compiled" ? compiled
      : [];
    return new Response(JSON.stringify(body), { status: 200, headers: { "content-type": "application/json" } });
  });
}

describe("KnowledgePage", () => {
  it("searches on submit, opens a document as Markdown without raw HTML, explains empty memory", async () => {
    const f = mockApi();
    useAuth.getState().setSession("t", { id: "u", username: "viewer", display_name: "Viewer", role: "viewer" });
    const { container } = render(
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <MemoryRouter><KnowledgePage /></MemoryRouter>
      </QueryClientProvider>,
    );
    expect(f.mock.calls.some(([u]) => String(u).includes("/knowledge/search"))).toBe(false);
    await userEvent.type(screen.getByLabelText("Search the knowledge base"), "pool timeouts");
    await userEvent.click(screen.getByRole("button", { name: "Search" }));
    await userEvent.click(await screen.findByRole("button", { name: "Runbook: DB pool exhaustion" }));
    expect(await screen.findByRole("heading", { name: "Diagnosis" })).toBeInTheDocument();
    expect(container.querySelector("table")).not.toBeNull();
    expect(container.querySelector("img")).toBeNull();
    await userEvent.click(screen.getByRole("tab", { name: "Incident memory" }));
    await waitFor(() => expect(screen.getByText("No validated memory yet")).toBeInTheDocument());
    await userEvent.click(screen.getByRole("tab", { name: "Runbook steps" }));
    const list = within(await screen.findByRole("list", { name: "Compiled runbooks" }));
    expect(list.getByText("rollout_restart")).toBeInTheDocument();
    expect(list.getByText("needs approver")).toBeInTheDocument();
    expect(list.getByText("1 error(s)")).toBeInTheDocument();
    expect(list.getByText(/is not an allowlisted action/)).toBeInTheDocument();
    f.mockRestore();
  });
});
