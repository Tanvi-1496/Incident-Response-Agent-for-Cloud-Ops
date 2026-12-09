import { createBrowserRouter } from "react-router";
import { AppShell } from "@/layout/AppShell";
import { RequireAuth } from "./RequireAuth";
import { LoginPage } from "@/pages/LoginPage";
import { DesignGallery } from "@/pages/DesignGallery";
import { PlannedPage } from "@/pages/PlannedPage";
import { NotFound } from "@/pages/NotFound";

export const router = createBrowserRouter([
  { path: "/login", element: <LoginPage /> },
  {
    element: (
      <RequireAuth>
        <AppShell />
      </RequireAuth>
    ),
    children: [
      { index: true, element: <PlannedPage title="Command Center" phase={11} sources={["/overview", "/analytics/summary"]} /> },
      { path: "incidents", element: <PlannedPage title="Live Incidents" phase={11} sources={["/incidents", "SSE /stream"]} /> },
      { path: "incidents/:key", element: <PlannedPage title="Investigation Workspace" phase={11} sources={["/incidents/{key}", "/incidents/{key}/evidence"]} /> },
      { path: "approvals", element: <PlannedPage title="Approvals" phase={11} sources={["/actions"]} /> },
      { path: "rca", element: <PlannedPage title="RCA Explorer" phase={11} sources={["/rca/hypotheses"]} /> },
      { path: "agents", element: <PlannedPage title="Agents" phase={11} sources={["/agents/stats"]} /> },
      { path: "topology", element: <PlannedPage title="Topology" phase={11} sources={["/topology"]} /> },
      { path: "metrics", element: <PlannedPage title="Metrics" phase={11} sources={["/telemetry/metrics/query"]} /> },
      { path: "logs", element: <PlannedPage title="Logs" phase={11} sources={["/telemetry/logs/templates"]} /> },
      { path: "history", element: <PlannedPage title="History" phase={11} sources={["/incidents/search"]} /> },
      { path: "knowledge", element: <PlannedPage title="Knowledge" phase={11} sources={["/knowledge/search"]} /> },
      { path: "analytics", element: <PlannedPage title="Analytics" phase={11} sources={["/analytics/summary"]} /> },
      { path: "settings", element: <PlannedPage title="Settings & Policies" phase={11} sources={["/me", "/policies"]} /> },
      { path: "design", element: <DesignGallery /> },
      { path: "*", element: <NotFound /> },
    ],
  },
]);
