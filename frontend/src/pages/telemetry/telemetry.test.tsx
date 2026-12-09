import { describe, expect, it, vi } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter } from "react-router";
import type { ReactNode } from "react";
import { useAuth } from "@/stores/auth";
import { MetricsPage } from "./MetricsPage";
import { LogsPage } from "./LogsPage";
import { fmtUnit } from "./shared";

// jsdom has no canvas; the chart is ECharts' concern, the page's job is what it asks for and shows around it.
vi.mock("@/components/charts/EChart", () => ({
  EChart: ({ ariaLabel }: { ariaLabel: string }) => <div role="img" aria-label={ariaLabel} />,
}));

const catalogue = [
  { name: "db_pool_utilisation", kind: "metric", source: "prometheus", description: "Pool in use / size", params: ["service"], unit: "ratio", worse_when: "higher" },
  { name: "error_logs", kind: "log", source: "loki", description: "Error lines", params: ["service"], unit: "", worse_when: "higher" },
  { name: "logs_matching", kind: "log", source: "loki", description: "Lines containing text", params: ["service", "text"], unit: "", worse_when: "higher" },
];

function result(template: string, body: object) {
  return { template, kind: "log", source: "loki", unit: "", backend: "fixture", start: 0, end: 1, step_s: 15, result: body };
}

function mockApi() {
  return vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
    const url = new URL(String(input), "http://x");
    const path = url.pathname.replace("/api/v1", "");
    let body: unknown = {};
    if (path === "/telemetry/catalogue") body = catalogue;
    if (path === "/telemetry/services") body = ["inventory", "orders"];
    if (path === "/telemetry/query") {
      const t = url.searchParams.get("template");
      body =
        t === "db_pool_utilisation"
          ? { ...result(t, { type: "series", series: [{ labels: { service: "inventory" }, points: [[1, 0.8], [2, 1]] }] }), kind: "metric", source: "prometheus", unit: "ratio" }
          : result(t ?? "", { type: "logs", lines: [{ ts: 1765300000, line: '<img src=x onerror="alert(1)"> timeout acquiring connection [REDACTED]' }] });
    }
    return new Response(JSON.stringify(body), { status: 200, headers: { "content-type": "application/json" } });
  });
}

function show(ui: ReactNode) {
  useAuth.getState().setSession("t", { id: "u", username: "viewer", display_name: "Viewer", role: "viewer" });
  return render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MemoryRouter>{ui}</MemoryRouter>
    </QueryClientProvider>,
  );
}

describe("MetricsPage", () => {
  it("charts catalogue metrics for the first service and labels recorded data", async () => {
    const f = mockApi();
    show(<MetricsPage />);
    expect(await screen.findByText("now 100.0 %")).toBeInTheDocument();
    expect(screen.getByText(/fixture \(recorded data\)/)).toBeInTheDocument();
    expect(screen.getByRole("img", { name: "db_pool_utilisation for inventory" })).toBeInTheDocument();
    const q = f.mock.calls.map(([u]) => String(u)).find((u) => u.includes("/telemetry/query"));
    expect(q).toContain("template=db_pool_utilisation");
    expect(q).toContain("service=inventory");
    f.mockRestore();
  });
});

describe("LogsPage", () => {
  it("renders untrusted lines as text and only searches once text is submitted", async () => {
    const f = mockApi();
    const { container } = show(<LogsPage />);
    expect(await screen.findByText(/timeout acquiring connection/)).toBeInTheDocument();
    expect(container.querySelector("img")).toBeNull();
    await userEvent.selectOptions(screen.getByLabelText("Query"), "logs_matching");
    expect(screen.getByText("Enter text to search for")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Search" })).toBeDisabled();
    await userEvent.type(screen.getByLabelText("Text to find"), "pool");
    await userEvent.click(screen.getByRole("button", { name: "Search" }));
    await waitFor(() =>
      expect(f.mock.calls.map(([u]) => String(u)).some((u) => u.includes("template=logs_matching") && u.includes("text=pool"))).toBe(true),
    );
    f.mockRestore();
  });
});

describe("fmtUnit", () => {
  it("formats catalogue units", () => {
    expect(fmtUnit(0.8, "ratio")).toBe("80.0 %");
    expect(fmtUnit(0.25, "s")).toBe("250 ms");
    expect(fmtUnit(null, "s")).toBe("—");
  });
});
