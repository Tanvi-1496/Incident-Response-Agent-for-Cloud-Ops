import { describe, expect, it, vi, beforeEach } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter, Route, Routes } from "react-router";
import type { ReactNode } from "react";
import { useAuth, type Role } from "@/stores/auth";
import type { Action } from "@/lib/api/types";
import { ActionCard } from "./ActionCard";
import { ReportPage } from "./ReportPage";

function wrap(ui: ReactNode, path = "/", route = "*") {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[path]}>
        <Routes>
          <Route path={route} element={ui} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

function signIn(role: Role) {
  useAuth.getState().setSession("test-token", { id: "u1", username: role, display_name: role, role });
}

function json(body: unknown, status = 200) {
  return new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } });
}

const base: Action = {
  key: "ACT-0003",
  action_type: "rollout_restart",
  title: "Rolling restart",
  target: { namespace: "meridian", name: "inventory" },
  params: {},
  rationale: "Restart releases leaked connections.",
  expected_benefit: "db_pool_utilisation returns to baseline",
  side_effects: "in-flight requests may fail",
  reversible: true,
  evidence: ["EV-000341"],
  rank: 1,
  risk_tier: "MEDIUM",
  required_role: "approver",
  rci: { score: 90, band: "high", components: [] },
  status: "approval_pending",
  preflight: { ok: true, checks: [{ name: "policy", ok: true, detail: "allowed" }], executor: "compose", simulated: true },
  precondition_hash: "abc",
  approval_expires_at: new Date(Date.now() + 10 * 60_000).toISOString(),
  action_digest: "d1g3st".padEnd(64, "0"),
  result: null,
  rollback: null,
  executed_at: null,
  created_at: new Date().toISOString(),
};

describe("ActionCard approval", () => {
  beforeEach(() => vi.restoreAllMocks());

  it("sends the exact action digest the approver saw", async () => {
    signIn("approver");
    const fetchMock = vi.spyOn(globalThis, "fetch").mockResolvedValue(json({ ...base, status: "approved" }));
    wrap(<ActionCard action={base} incidentKey="INC-0012" onEvidence={() => undefined} />);
    await userEvent.click(screen.getByRole("button", { name: /approve…/i }));
    await userEvent.click(await screen.findByRole("button", { name: /approve and execute/i }));
    await waitFor(() => expect(fetchMock).toHaveBeenCalled());
    const [url, init] = fetchMock.mock.calls[0]!;
    expect(String(url)).toContain("/actions/ACT-0003/approve");
    expect(JSON.parse(String(init?.body))).toMatchObject({ action_digest: base.action_digest, authorise_high: false });
  });

  it("disables approval for a role below the tier's requirement and says why", () => {
    signIn("responder");
    wrap(<ActionCard action={base} incidentKey="INC-0012" onEvidence={() => undefined} />);
    expect(screen.getByRole("button", { name: /approve…/i })).toBeDisabled();
    expect(screen.getByText(/needs the approver role/i)).toBeInTheDocument();
  });

  it("requires explicit authorisation and a reason for a HIGH-risk action", async () => {
    signIn("admin");
    wrap(<ActionCard action={{ ...base, risk_tier: "HIGH", required_role: "admin" }} incidentKey="INC-0012" onEvidence={() => undefined} />);
    await userEvent.click(screen.getByRole("button", { name: /approve…/i }));
    const go = await screen.findByRole("button", { name: /approve and execute/i });
    expect(go).toBeDisabled();
    await userEvent.type(screen.getByRole("textbox"), "rollback after bad deploy");
    expect(go).toBeDisabled();
    await userEvent.click(screen.getByRole("checkbox", { name: /authorise this high-risk action/i }));
    expect(go).toBeEnabled();
  });

  it("refuses an expired approval window", () => {
    signIn("approver");
    wrap(<ActionCard action={{ ...base, approval_expires_at: new Date(Date.now() - 1000).toISOString() }} incidentKey="INC-0012" onEvidence={() => undefined} />);
    expect(screen.getByRole("button", { name: /approve…/i })).toBeDisabled();
    expect(screen.getByText(/approval window expired/i)).toBeInTheDocument();
  });
});

describe("ReportPage", () => {
  beforeEach(() => vi.restoreAllMocks());

  it("renders markdown tables but never raw HTML from the report", async () => {
    signIn("viewer");
    const markdown = [
      "# INC-0012: pool exhaustion",
      "",
      'Log line: <img src="x" onerror="alert(1)"> quoted from an untrusted source',
      "",
      "| Proposal | Status |",
      "|---|---|",
      "| ACT-0003 | verified |",
    ].join("\n");
    vi.spyOn(globalThis, "fetch").mockResolvedValue(json([{ key: "R1", kind: "summary", markdown, created_at: "", model: "heuristic" }]));
    const { container } = wrap(<ReportPage />, "/incidents/INC-0012/report", "/incidents/:key/report");
    expect(await screen.findByRole("heading", { level: 1, name: /INC-0012/ })).toBeInTheDocument();
    expect(screen.getByRole("cell", { name: "ACT-0003" })).toBeInTheDocument();
    expect(container.querySelector("img")).toBeNull();
    expect(screen.getByRole("button", { name: /print/i })).toBeInTheDocument();
  });
});
