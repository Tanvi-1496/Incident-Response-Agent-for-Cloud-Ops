import {
  Activity, BookOpen, Boxes, ChartNoAxesCombined, FileSearch, GitBranch, History, LayoutDashboard,
  FlaskConical, ScrollText, Settings, ShieldCheck, Siren, Waypoints,
} from "lucide-react";
import type { ComponentType } from "react";

export interface NavItem {
  to: string;
  label: string;
  icon: ComponentType<{ size?: number; className?: string; "aria-hidden"?: boolean }>;
  /** Two-key shortcut after pressing "g". */
  key?: string;
}

export interface NavGroup {
  label: string;
  items: NavItem[];
}

export const NAV: NavGroup[] = [
  {
    label: "Operate",
    items: [
      { to: "/", label: "Command Center", icon: LayoutDashboard, key: "c" },
      { to: "/incidents", label: "Live Incidents", icon: Siren, key: "i" },
      { to: "/approvals", label: "Approvals", icon: ShieldCheck, key: "a" },
    ],
  },
  {
    label: "Investigate",
    items: [
      { to: "/rca", label: "RCA Explorer", icon: FileSearch, key: "r" },
      { to: "/agents", label: "Agents", icon: Waypoints, key: "g" },
      { to: "/topology", label: "Topology", icon: GitBranch, key: "t" },
      { to: "/metrics", label: "Metrics", icon: Activity, key: "m" },
      { to: "/logs", label: "Logs", icon: ScrollText, key: "l" },
    ],
  },
  {
    label: "Learn",
    items: [
      { to: "/history", label: "History", icon: History, key: "h" },
      { to: "/knowledge", label: "Knowledge", icon: BookOpen, key: "k" },
      { to: "/analytics", label: "Analytics", icon: ChartNoAxesCombined, key: "y" },
      { to: "/proving", label: "Proving Ground", icon: FlaskConical, key: "p" },
    ],
  },
  {
    label: "Govern",
    items: [
      { to: "/settings", label: "Settings & Policies", icon: Settings, key: "s" },
      { to: "/design", label: "Design system", icon: Boxes },
    ],
  },
];

export const ALL_NAV_ITEMS = NAV.flatMap((g) => g.items);
