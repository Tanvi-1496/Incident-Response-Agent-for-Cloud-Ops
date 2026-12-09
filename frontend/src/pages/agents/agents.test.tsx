import { describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter } from "react-router";
import { useAuth } from "@/stores/auth";
import type { AgentRun, DecisionGraph } from "@/lib/api/types";
import { COL_X, layoutGraph, neighbourhood } from "./layout";
import { AgentsPage } from "./AgentsPage";

const graph: DecisionGraph = {
  incident: "INC-0012",
  nodes: [
    { id: "agent:infrastructure", type: "agent", label: "infrastructure" },
    { id: "agent:rca", type: "agent", label: "rca" },
    { id: "EV-1", type: "evidence", label: "db_pool_utilisation" },
    { id: "EV-2", type: "evidence", label: "error_logs" },
    { id: "hyp:H1", type: "hypothesis", label: "H1 pool exhaustion", confidence: 0.95, root_cause: true },
    { id: "ACT-0003", type: "action", label: "rollout_restart" },
    { id: "test:1", type: "test", label: "origin_first", outcome: "survived" },
  ],
  edges: [
    { source: "agent:infrastructure", target: "EV-1", relation: "collected" },
    { source: "EV-1", target: "hyp:H1", relation: "supports" },
    { source: "hyp:H1", target: "test:1", relation: "tested_by" },
    { source: "ACT-0003", target: "hyp:H1", relation: "addresses" },
  ],
};

describe("decision graph layout", () => {
  it("places node types in reading-order columns, actions under tests", () => {
    const placed = new Map(layoutGraph(graph).map((p) => [p.node.id, p]));
    expect(placed.get("agent:rca")!.x).toBe(0);
    expect(placed.get("EV-1")!.x).toBe(COL_X);
    expect(placed.get("hyp:H1")!.x).toBe(2 * COL_X);
    expect(placed.get("test:1")!.x).toBe(3 * COL_X);
    expect(placed.get("ACT-0003")!.x).toBe(3 * COL_X);
    expect(placed.get("ACT-0003")!.y).toBeGreaterThan(placed.get("test:1")!.y);
  });

  it("is deterministic", () => {
    expect(layoutGraph(graph)).toEqual(layoutGraph(graph));
  });

  it("selects a node with everything one edge away", () => {
    expect([...neighbourhood(graph, "hyp:H1")!].sort()).toEqual(["ACT-0003", "EV-1", "hyp:H1", "test:1"]);
    expect(neighbourhood(graph, null)).toBeNull();
  });
});

describe("AgentsPage", () => {
  it("states plainly when a run used no LLM", async () => {
    const run: AgentRun = {
      id: "r1", agent: "rca", status: "succeeded", round: 1, started_at: "2026-12-09T18:35:30Z",
      ended_at: "2026-12-09T18:35:31Z", tokens_in: 0, tokens_out: 0, cost_usd: 0, provider: "heuristic",
      model: null, retries: 0, error: null, output_summary: "Leading hypothesis: pool exhaustion", tool_calls: [], llm_calls: [],
    };
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const u = String(input);
      const body = u.includes("/decision-graph") ? graph : u.includes("/agents") ? [run] : { items: [{ key: "INC-0012", status: "resolved" }], total: 1 };
      return new Response(JSON.stringify(body), { status: 200, headers: { "content-type": "application/json" } });
    });
    useAuth.getState().setSession("t", { id: "u", username: "vic", display_name: "Vic", role: "viewer" });
    render(
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <MemoryRouter initialEntries={["/agents?incident=INC-0012"]}>
          <AgentsPage />
        </MemoryRouter>
      </QueryClientProvider>,
    );
    expect(await screen.findByText(/deterministic \(heuristic\), no LLM call/)).toBeInTheDocument();
    expect(await screen.findByText("7 nodes · 4 edges")).toBeInTheDocument();
    expect(screen.getByTestId("decision-graph")).toBeInTheDocument();
  });

  it("requests nothing for an empty incident key while the incident list loads", async () => {
    const urls: string[] = [];
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const u = String(input);
      urls.push(u);
      const body = u.includes("/decision-graph") ? graph : u.includes("/agents") ? [] : { items: [{ key: "INC-0012", status: "resolved" }], total: 1 };
      return new Response(JSON.stringify(body), { status: 200, headers: { "content-type": "application/json" } });
    });
    useAuth.getState().setSession("t", { id: "u", username: "vic", display_name: "Vic", role: "viewer" });
    render(
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <MemoryRouter initialEntries={["/agents"]}>
          <AgentsPage />
        </MemoryRouter>
      </QueryClientProvider>,
    );
    expect(await screen.findByText("7 nodes · 4 edges")).toBeInTheDocument();
    expect(urls.filter((u) => u.includes("/incidents//"))).toEqual([]);
    expect(urls.some((u) => u.includes("/incidents/INC-0012/decision-graph"))).toBe(true);
  });
});
