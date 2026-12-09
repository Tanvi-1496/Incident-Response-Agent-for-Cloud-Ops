import { describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { useAuth } from "@/stores/auth";
import { ChangeLog } from "./ChangeLog";

function show(rows: unknown[]) {
  const f = vi.spyOn(globalThis, "fetch").mockImplementation(async () =>
    new Response(JSON.stringify(rows), { status: 200, headers: { "content-type": "application/json" } }),
  );
  useAuth.getState().setSession("t", { id: "u", username: "viewer", display_name: "Viewer", role: "viewer" });
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <ChangeLog service="inventory" />
    </QueryClientProvider>,
  );
  return f;
}

describe("ChangeLog", () => {
  it("labels every source and asks for one service", async () => {
    const f = show([
      { ts: "2026-12-09T19:37:35Z", kind: "remediation", namespace: "meridian", target: "inventory", revision: "ACT-0013", summary: "AEGIS rollout_restart on inventory", details: {}, source: "aegis-warden" },
      { ts: "2026-12-09T19:00:00Z", kind: "deployment", namespace: "meridian", target: "inventory", revision: "1.1.0", summary: "inventory now runs version 1.1.0", details: {}, source: "prometheus:build_info" },
    ]);
    expect(await screen.findByText("AEGIS action")).toBeInTheDocument();
    expect(screen.getByText("detected from build_info")).toBeInTheDocument();
    expect(screen.getByText("2 in the last 24 h")).toBeInTheDocument();
    expect(String(f.mock.calls[0]?.[0])).toContain("service=inventory");
    f.mockRestore();
  });

  it("explains where changes come from when there are none", async () => {
    const f = show([]);
    expect(await screen.findByText("No recorded changes")).toBeInTheDocument();
    f.mockRestore();
  });
});
