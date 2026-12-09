import { describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter } from "react-router";
import { useAuth } from "@/stores/auth";
import { AnalyticsPage } from "./AnalyticsPage";

vi.mock("@/components/charts/EChart", () => ({ EChart: ({ ariaLabel }: { ariaLabel: string }) => <div role="img" aria-label={ariaLabel} /> }));

const empty = { n: 0, median_s: null, p90_s: null };
const summary = {
  window_days: 30, since: "", generated_at: "", open_total: 0, open_by_status: {}, open_by_severity: {},
  detected: 3, resolved: 2, escalated: 1, by_mode: {}, by_fault_class: { db_pool_exhaustion: 2 },
  mtta: empty, mttr: { n: 2, median_s: 300, p90_s: 360 }, time_to_detect: empty, root_cause_rate: 0.5,
  hypotheses: { survived: 4 }, actions_by_status: {}, verification: {}, agents: [], tokens: 0, cost_usd: 0,
  daily: [{ day: "2026-12-09", detected: 3, resolved: 2 }],
};

describe("AnalyticsPage", () => {
  it("shows sample sizes, dashes for empty durations, and refetches for another window", async () => {
    const f = vi.spyOn(globalThis, "fetch").mockImplementation(async () =>
      new Response(JSON.stringify(summary), { status: 200, headers: { "content-type": "application/json" } }),
    );
    useAuth.getState().setSession("t", { id: "u", username: "viewer", display_name: "Viewer", role: "viewer" });
    render(
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <MemoryRouter><AnalyticsPage /></MemoryRouter>
      </QueryClientProvider>,
    );
    expect(await screen.findByText("n=2")).toBeInTheDocument();
    expect(screen.getByText("n=0")).toBeInTheDocument();
    expect(screen.getAllByText("—").length).toBeGreaterThan(0);
    expect(screen.getByText("No actions")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "90 days" }));
    expect(f.mock.calls.some(([u]) => String(u).includes("days=90"))).toBe(true);
    f.mockRestore();
  });
});
