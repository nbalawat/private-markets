import { Boxes, Library, Briefcase, FileText, Gauge, Landmark, Layers, MessagesSquare, Network, ShieldCheck, Users, Wallet, Workflow, type LucideIcon } from "lucide-react";
import type { Side } from "./session";

export interface NavItem {
  to: string;
  label: string;
  icon: LucideIcon;
  /** "g <key>" shortcut */
  key?: string;
  keywords?: string;
}

export const LP_NAV: NavItem[] = [
  { to: "/lp/briefing", label: "Briefing", icon: Gauge, key: "b", keywords: "home summary programme" },
  { to: "/lp/portfolio", label: "Portfolio", icon: Briefcase, key: "f", keywords: "funds tvpi dpi irr j-curve" },
  { to: "/lp/cash", label: "Cash & liquidity", icon: Wallet, key: "c", keywords: "capital calls distributions forecast notices acknowledge" },
  { to: "/lp/exposure", label: "Exposure", icon: Network, key: "e", keywords: "look-through sector region country sponsor graph" },
  { to: "/lp/documents", label: "Documents & notices", icon: FileText, key: "d", keywords: "notices statements reports" },
  { to: "/lp/requests", label: "Requests", icon: MessagesSquare, key: "r", keywords: "questions support ir" },
  { to: "/lp/metrics", label: "Metric library", icon: Library, key: "m", keywords: "definitions glossary formula standard pme irr tvpi how calculated" },
];

export const GP_NAV: NavItem[] = [
  { to: "/gp/briefing", label: "Briefing", icon: Gauge, key: "b", keywords: "home firm summary" },
  { to: "/gp/funds", label: "Funds", icon: Layers, key: "f", keywords: "quartile tvpi pme deals" },
  { to: "/gp/credit", label: "Private credit", icon: Landmark, key: "c", keywords: "watchlist covenants borrowers loans sponsors" },
  { to: "/gp/investors", label: "Investors", icon: Users, key: "i", keywords: "lp 360 directory" },
  { to: "/gp/operations", label: "Operations", icon: Workflow, key: "o", keywords: "capital call distribution approvals close commentary audit requests" },
  { to: "/gp/data-quality", label: "Data quality", icon: ShieldCheck, key: "q", keywords: "dq controls graph integrity" },
  { to: "/gp/platform", label: "Platform", icon: Boxes, key: "p", keywords: "databricks capabilities unity catalog lakebase genie" },
  { to: "/gp/metrics", label: "Metric library", icon: Library, key: "m", keywords: "definitions glossary formula standard pme irr tvpi how calculated" },
];

export function navFor(side: Side): NavItem[] {
  return side === "gp" ? GP_NAV : LP_NAV;
}
