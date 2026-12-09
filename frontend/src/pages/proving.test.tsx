import { describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter } from "react-router";
import { useAuth } from "@/stores/auth";
import { ProvingGroundPage } from "./ProvingGroundPage";

const v = (o: Partial<Record<string, unknown>>) => ({
  scenarios: 2, completed: 2, errors: 0, root_cause_accuracy: 0.5, leading_accuracy: 1, conclusion_rate: 0.5,
  false_conclusions: 0, service_accuracy: 1, fault_accuracy: 1, action_accuracy: 1, brier: 0.1, misattributions: 0,
  median_duration_s: 0.4, ...o,
});
const batches = [
  {
    batch: "PG-1", finished_at: "2026-12-09T20:13:21Z", scenarios: 2, providers: ["heuristic"],
    summary: { multi_agent: v({}), alert_baseline: v({ root_cause_accuracy: 0.5, false_conclusions: 1, brier: null }) },
  },
];
const runs = [
  { scenario: "cpu", variant: "multi_agent", status: "completed", provider: "heuristic",
    ground_truth: { service: "catalog", fault_class: "cpu_saturation" },
    scores: { service: "catalog", fault_class: "cpu_saturation", leading_correct: true, concluded: true, confidence: 0.83, actions: ["scale_replicas"], action_correct: true } },
  { scenario: "psp", variant: "multi_agent", status: "completed", provider: "heuristic",
    ground_truth: { service: "psp-sim", fault_class: "dependency_failure" },
    scores: { service: "psp-sim", fault_class: "dependency_failure", leading_correct: true, concluded: false, confidence: 0.54, actions: [], action_correct: true } },
  { scenario: "cpu", variant: "alert_baseline", status: "completed", provider: null,
    ground_truth: { service: "catalog", fault_class: "cpu_saturation" }, scores: {} },
];

function mount(body: (url: string) => unknown) {
  vi.spyOn(globalThis, "fetch").mockImplementation(async (input) =>
    new Response(JSON.stringify(body(String(input))), { status: 200, headers: { "content-type": "application/json" } }),
  );
  useAuth.getState().setSession("t", { id: "u", username: "viewer", display_name: "Viewer", role: "viewer" });
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MemoryRouter><ProvingGroundPage /></MemoryRouter>
    </QueryClientProvider>,
  );
}

describe("ProvingGroundPage", () => {
  it("shows the scoreboard for both variants and the AEGIS scenario rows", async () => {
    mount((url) => (url.includes("/batches/PG-1") ? runs : batches));
    expect(await screen.findByText("AEGIS (multi-agent)")).toBeInTheDocument();
    expect(screen.getByText("Alert-only baseline")).toBeInTheDocument();
    expect(await screen.findByText("cpu")).toBeInTheDocument();
    expect(screen.getByText("escalated")).toBeInTheDocument();
    expect(screen.getByText("concluded")).toBeInTheDocument();
    expect(screen.getByText(/provider heuristic/)).toBeInTheDocument();
    // Baseline rows are not listed as scenarios.
    expect(screen.getAllByText("cpu")).toHaveLength(1);
  });

  it("explains how to publish a batch when there is none", async () => {
    mount(() => []);
    expect(await screen.findByText("No published batches")).toBeInTheDocument();
  });
});
