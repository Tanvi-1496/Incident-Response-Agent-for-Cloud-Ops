import { describe, expect, it, vi } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter } from "react-router";
import { useAuth } from "@/stores/auth";
import type { AnalyticsSummary } from "@/lib/api/types";
import { CommandCenterPage } from "./CommandCenterPage";

const empty = { n: 0, median_s: null, p90_s: null };
function summary(days: number, over: Partial<AnalyticsSummary> = {}): AnalyticsSummary {
  return {
    window_days: days, since: "", generated_at: "", open_total: 0, open_by_status: {}, open_by_severity: {},
    detected: 0, resolved: 0, escalated: 0, by_mode: {}, by_fault_class: {}, mtta: empty, mttr: empty,
    time_to_detect: empty, root_cause_rate: null, hypotheses: {}, actions_by_status: {}, verification: {},
    agents: [], tokens: 0, cost_usd: 0, daily: [], ...over,
  };
}

function mockApi() {
  return vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
    const url = new URL(String(input), "http://x");
    const body =
      url.pathname.endsWith("/analytics/summary")
        ? Number(url.searchParams.get("days")) === 7
          ? summary(7, {
              open_total: 1, mttr: { n: 3, median_s: 252, p90_s: 400 }, root_cause_rate: 0.75,
              verification: { verified: 2, failed: 1 }, by_fault_class: { db_pool_exhaustion: 2 },
            })
          : summary(Number(url.searchParams.get("days")))
        : url.pathname.endsWith("/slo")
          ? [
              {
                slo: "gateway-availability", service: "gateway", objective: 0.995, period_days: 30,
                burn: { "5m": 2, "1h": 2, "6h": 2, "1d": 2, "3d": 2 }, level: "ticket",
                budget_remaining: 0.8, exhaustion_s: 12 * 86400, coverage_s: 259200, reason: "", description: "",
              },
              {
                slo: "orders-availability", service: "orders", objective: 0.995, period_days: 30,
                burn: { "5m": null }, level: "no_data", budget_remaining: null, exhaustion_s: null,
                coverage_s: 0, reason: "", description: "",
              },
            ]
          : url.pathname.endsWith("/changes")
            ? []
            : { items: [], total: 0 };
    return new Response(JSON.stringify(body), { status: 200, headers: { "content-type": "application/json" } });
  });
}

function renderPage() {
  useAuth.getState().setSession("t", { id: "u", username: "vic", display_name: "Vic", role: "viewer" });
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter>
        <CommandCenterPage />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

describe("CommandCenterPage", () => {
  it("shows stored figures with their sample sizes, and nulls as a dash", async () => {
    mockApi();
    renderPage();
    expect(await screen.findByText("4m 12s")).toBeInTheDocument(); // MTTR median
    expect(screen.getByText("n=3")).toBeInTheDocument();
    expect(screen.getByText("75%")).toBeInTheDocument();
    expect(screen.getByText("2/3")).toBeInTheDocument();
    expect(screen.getByText("n=0")).toBeInTheDocument(); // MTTA has no samples …
    expect(screen.getAllByText("—").length).toBeGreaterThan(0); // … and is not shown as 0
    expect(screen.getByText(/db pool exhaustion ×2/i)).toBeInTheDocument();
  });

  it("shows SLO burn, budget and the exhaustion forecast; no data is not shown as healthy", async () => {
    mockApi();
    renderPage();
    expect(await screen.findByText("slow burn")).toBeInTheDocument();
    expect(screen.getByText("80%")).toBeInTheDocument();
    expect(screen.getByText("~12 days")).toBeInTheDocument();
    expect(screen.getByText("no data")).toBeInTheDocument();
    expect(screen.queryByText("within budget")).not.toBeInTheDocument();
  });

  it("refetches for the chosen window", async () => {
    const f = mockApi();
    renderPage();
    await screen.findByText("4m 12s");
    await userEvent.click(screen.getByRole("button", { name: "24h" }));
    await waitFor(() => expect(f.mock.calls.some(([u]) => String(u).includes("days=1"))).toBe(true));
    expect(screen.getByRole("button", { name: "24h" })).toHaveAttribute("aria-pressed", "true");
    expect(await screen.findByText("No incidents in this window")).toBeInTheDocument();
  });
});
