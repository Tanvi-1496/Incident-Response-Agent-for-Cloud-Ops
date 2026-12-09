import { createBrowserRouter } from "react-router";
import { AppShell } from "@/layout/AppShell";
import { RequireAuth } from "./RequireAuth";
import { LoginPage } from "@/pages/LoginPage";
import { DesignGallery } from "@/pages/DesignGallery";
import { PlannedPage } from "@/pages/PlannedPage";
import { NotFound } from "@/pages/NotFound";
import { IncidentsPage } from "@/pages/incidents/IncidentsPage";
import { WorkspacePage } from "@/pages/workspace/WorkspacePage";
import { ReportPage } from "@/pages/workspace/ReportPage";
import { ApprovalsPage } from "@/pages/ApprovalsPage";
import { CommandCenterPage } from "@/pages/CommandCenterPage";
import { AgentsPage } from "@/pages/agents/AgentsPage";
import { TopologyPage } from "@/pages/topology/TopologyPage";

export const router = createBrowserRouter([
  { path: "/login", element: <LoginPage /> },
  {
    element: (
      <RequireAuth>
        <AppShell />
      </RequireAuth>
    ),
    children: [
      { index: true, element: <CommandCenterPage /> },
      { path: "incidents", element: <IncidentsPage /> },
      { path: "incidents/:key", element: <WorkspacePage /> },
      { path: "incidents/:key/report", element: <ReportPage /> },
      { path: "approvals", element: <ApprovalsPage /> },
      { path: "rca", element: <PlannedPage title="RCA Explorer" phase={11} sources={["/rca/hypotheses"]} /> },
      { path: "agents", element: <AgentsPage /> },
      { path: "topology", element: <TopologyPage /> },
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
