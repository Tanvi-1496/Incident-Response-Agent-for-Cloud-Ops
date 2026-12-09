import { describe, expect, it, vi } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter } from "react-router";
import type { ReactNode } from "react";
import { useAuth, type Role } from "@/stores/auth";
import { HistoryPage } from "./HistoryPage";
import { RcaExplorerPage } from "./RcaExplorerPage";
import { SettingsPage } from "./SettingsPage";

const summary = {
  hypotheses: 2, incidents: 1,
  faults: [{ fault_class: "db_pool_exhaustion", hypotheses: 1, by_status: { survived: 1 }, named_root_cause: 1, operator: { confirm_root_cause: 1 } }],
  tests: [{ template: "origin_first", runs: 2, by_outcome: { survived: 1, refuted: 1 } }],
};
const routes: Record<string, unknown> = {
  "/rca/summary": summary,
  "/rca/hypotheses": [{
    incident: "INC-0019", incident_title: "t", incident_status: "resolved", label: "H1", title: "Pool exhaustion in inventory",
    fault_class: "db_pool_exhaustion", component: "inventory", status: "survived", relation: "supported_cause",
    prior: 0.66, confidence: 0.78, is_root_cause: true, tests: [{ template: "origin_first", outcome: "survived", evidence: "EV-1" }],
  }],
  "/incidents": { items: [], total: 0 },
  "/system/status": { version: "0.1", mode: "demo", llm_provider: "gemini", llm_effective_provider: "heuristic", llm_fallback: ["heuristic"], llm_models: {}, telemetry_backend: "prometheus", kube_enabled: false, dependencies: [] },
  "/policies": { actions: [], approval_ttl_minutes: 15, high_risk_rules: [], namespaces: ["meridian"], services: [], executor: "compose", opa_enforced: true, auto_plan_remediation: true, recovery_window_s: 120, guarantees: [] },
  "/audit": [{ id: 7, ts: "2026-12-09T19:04:57Z", actor: "approver", action: "action.approved", subject: "ACT-0011", payload: {}, prev_hash: "a", hash: "abcdef0123456789" }],
  "/audit/verify": { ok: true, records: 512, first_break_id: null, reason: null, head: "x" },
  "/users": [{ id: "1", username: "approver", display_name: "Approver", role: "approver", last_login_at: null }],
};

function mockApi() {
  return vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
    const path = new URL(String(input), "http://x").pathname.replace("/api/v1", "");
    return new Response(JSON.stringify(routes[path] ?? {}), { status: 200, headers: { "content-type": "application/json" } });
  });
}

function show(ui: ReactNode, role: Role) {
  useAuth.getState().setSession("t", { id: "u", username: role, display_name: role, role });
  return render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MemoryRouter>{ui}</MemoryRouter>
    </QueryClientProvider>,
  );
}

describe("HistoryPage", () => {
  it("asks the API for closed incidents with the chosen filters", async () => {
    const f = mockApi();
    show(<HistoryPage />, "viewer");
    await userEvent.selectOptions(screen.getByLabelText("Severity"), "sev2");
    await userEvent.selectOptions(await screen.findByLabelText("Root cause"), "db_pool_exhaustion");
    await waitFor(() => {
      const urls = f.mock.calls.map(([u]) => String(u));
      expect(urls.some((u) => u.includes("state=closed") && u.includes("severity=sev2") && u.includes("fault_class=db_pool_exhaustion"))).toBe(true);
    });
  });
});

describe("RcaExplorerPage", () => {
  it("shows Tribunal outcomes and hypotheses with prior → posterior", async () => {
    mockApi();
    show(<RcaExplorerPage />, "viewer");
    expect(await screen.findByText("Pool exhaustion in inventory")).toBeInTheDocument();
    expect(screen.getByText("66% → 78%")).toBeInTheDocument();
    expect(screen.getByRole("img", { name: "survived 1, refuted 1" })).toBeInTheDocument();
  });
});

describe("SettingsPage", () => {
  it("hides the audit log and users from a viewer", async () => {
    mockApi();
    show(<SettingsPage />, "viewer");
    expect(await screen.findByRole("tab", { name: "System" })).toBeInTheDocument();
    expect(screen.queryByRole("tab", { name: "Audit log" })).toBeNull();
    expect(screen.queryByRole("tab", { name: "Users" })).toBeNull();
  });

  it("says when the configured LLM is not the one answering", async () => {
    mockApi();
    show(<SettingsPage />, "viewer");
    expect(await screen.findByText("gemini is not configured (no API key): heuristic is answering")).toBeInTheDocument();
  });

  it("lets an admin verify the audit chain and see users", async () => {
    mockApi();
    show(<SettingsPage />, "admin");
    await userEvent.click(await screen.findByRole("tab", { name: "Audit log" }));
    expect(await screen.findByText("action.approved")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Verify hash chain" }));
    expect(await screen.findByRole("status")).toHaveTextContent("Chain intact: 512 records");
    await userEvent.click(screen.getByRole("tab", { name: "Users" }));
    expect(await screen.findByRole("button", { name: "Create" })).toBeDisabled(); // empty form is invalid
  });
});
