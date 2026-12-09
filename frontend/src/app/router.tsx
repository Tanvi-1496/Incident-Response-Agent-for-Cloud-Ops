import { createBrowserRouter } from "react-router";
import { AppShell } from "@/layout/AppShell";
import { RequireAuth } from "./RequireAuth";
import { LoginPage } from "@/pages/LoginPage";
import { DesignGallery } from "@/pages/DesignGallery";
import { MetricsPage } from "@/pages/telemetry/MetricsPage";
import { LogsPage } from "@/pages/telemetry/LogsPage";
import { KnowledgePage } from "@/pages/KnowledgePage";
import { ProvingGroundPage } from "@/pages/ProvingGroundPage";
import { AnalyticsPage } from "@/pages/AnalyticsPage";
import { NotFound } from "@/pages/NotFound";
import { IncidentsPage } from "@/pages/incidents/IncidentsPage";
import { WorkspacePage } from "@/pages/workspace/WorkspacePage";
import { ReportPage } from "@/pages/workspace/ReportPage";
import { ApprovalsPage } from "@/pages/ApprovalsPage";
import { CommandCenterPage } from "@/pages/CommandCenterPage";
import { AgentsPage } from "@/pages/agents/AgentsPage";
import { TopologyPage } from "@/pages/topology/TopologyPage";
import { HistoryPage } from "@/pages/HistoryPage";
import { RcaExplorerPage } from "@/pages/RcaExplorerPage";
import { SettingsPage } from "@/pages/SettingsPage";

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
      { path: "rca", element: <RcaExplorerPage /> },
      { path: "agents", element: <AgentsPage /> },
      { path: "topology", element: <TopologyPage /> },
      { path: "metrics", element: <MetricsPage /> },
      { path: "logs", element: <LogsPage /> },
      { path: "history", element: <HistoryPage /> },
      { path: "knowledge", element: <KnowledgePage /> },
      { path: "analytics", element: <AnalyticsPage /> },
      { path: "proving", element: <ProvingGroundPage /> },
      { path: "settings", element: <SettingsPage /> },
      { path: "design", element: <DesignGallery /> },
      { path: "*", element: <NotFound /> },
    ],
  },
]);
