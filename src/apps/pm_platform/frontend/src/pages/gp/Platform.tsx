import { Link } from "react-router-dom";
import { AppWindow, Boxes, BrainCircuit, Database, FlaskConical, GitBranch, KeyRound, LayoutGrid, Network, Ruler, Share2, ShieldCheck, Sparkles, Workflow, type LucideIcon } from "lucide-react";
import { useSession } from "@/app/session";
import { Card, Chip, cx, PageHeader } from "@/components/ui";

interface Capability {
  name: string;
  icon: LucideIcon;
  what: string;
  powers: { label: string; to: string }[];
  status: (c: NonNullable<ReturnType<typeof useSession>["session"]>["capabilities"]) => { live: boolean; note: string };
}

const CAPS: Capability[] = [
  {
    name: "Lakeflow Declarative Pipelines",
    icon: Workflow,
    what: "Bronze → silver → gold pipelines with expectations: fund cash flows, NAVs, loan tapes, covenant tests. Quarantined rows and auto-corrections feed the DQ scorecard.",
    powers: [{ label: "Data quality", to: "/gp/data-quality" }, { label: "Restatement markers", to: "/gp/funds" }],
    status: (c) => ({ live: c.unity_catalog, note: c.unity_catalog ? "Running on Databricks" : "Same pipeline code run locally" }),
  },
  {
    name: "Unity Catalog — row filters & column masks",
    icon: ShieldCheck,
    what: "Row-secured views (governance.investor_row_visible) limit every LP query to the investors the signed-in user is entitled to; governance.mask_pii masks tax ids and emails; gp_role() drives GP permissions. The app re-checks scope as defence in depth.",
    powers: [{ label: "LP portal entitlements", to: "/lp/briefing" }, { label: "Investor switcher", to: "/lp/briefing" }],
    status: (c) => ({ live: c.unity_catalog, note: c.unity_catalog ? "Enforced by UC on behalf of the user" : "Emulated by demo personas" }),
  },
  {
    name: "Unity Catalog comments → glossary",
    icon: Ruler,
    what: "Every column carries a definition, unit and formula. The explain popover on every KPI and column header reads them via /api/define.",
    powers: [{ label: "Hover any metric", to: "/gp/funds" }],
    status: (c) => ({ live: true, note: c.unity_catalog ? "semantic.column_dictionary" : "Read from the canonical model files" }),
  },
  {
    name: "Canonical data model",
    icon: LayoutGrid,
    what: "One governed model for funds, investors, deals, loans, covenants and cash flows — the same tables back the LP portal, GP workbench, Genie and Delta Sharing.",
    powers: [{ label: "Funds", to: "/gp/funds" }, { label: "Private credit", to: "/gp/credit" }],
    status: () => ({ live: true, note: "pm_canonical" }),
  },
  {
    name: "Metric views",
    icon: Database,
    what: "TVPI, DPI, IRR, KS-PME, direct alpha and credit KPIs are defined once as metric views, so every page and every Ask answer uses identical formulas.",
    powers: [{ label: "Briefing KPIs", to: "/gp/briefing" }],
    status: (c) => ({ live: c.metric_views, note: c.metric_views ? "UC metric views" : "Equivalent SQL over gold tables" }),
  },
  {
    name: "Genie",
    icon: Sparkles,
    what: "Ask falls back to a Genie space (on behalf of the user, so row filters apply) when no governed tool matches the question.",
    powers: [{ label: "Ask panel", to: "/gp/briefing" }],
    status: (c) => ({ live: c.genie, note: c.genie ? "Genie space connected" : c.genie_reason ?? "Not configured" }),
  },
  {
    name: "Knowledge graph (UC table functions)",
    icon: Network,
    what: "kg.lp_look_through, kg.sponsor_exposure, kg.obligor_overlap, kg.neighbors run as Unity Catalog functions over row-secured node/edge views.",
    powers: [{ label: "LP look-through", to: "/lp/exposure" }, { label: "Sponsor exposure", to: "/gp/credit?tab=sponsors" }, { label: "⌘K entity search", to: "/gp/briefing" }],
    status: (c) => ({ live: c.knowledge_graph, note: "Live" }),
  },
  {
    name: "Lakebase (Postgres)",
    icon: GitBranch,
    what: "Operational state: notice batches, four-eyes approvals, acknowledgements, LP requests, sign-offs, commentary versions, credit actions and the audit log.",
    powers: [{ label: "Operations", to: "/gp/operations" }, { label: "Acknowledgements", to: "/lp/cash" }],
    status: (c) => ({ live: c.lakebase, note: c.ops_store }),
  },
  {
    name: "AI functions",
    icon: BrainCircuit,
    what: "ai_query drafts quarterly commentary from governed metrics; numbers stay bound to query results and every draft needs four-eyes approval.",
    powers: [{ label: "Commentary draft", to: "/gp/operations?tab=close" }],
    status: (c) => ({ live: c.ai_functions, note: c.ai_functions ? "ai_query on serving endpoint" : "Deterministic template locally" }),
  },
  {
    name: "MLflow models",
    icon: FlaskConical,
    what: "A Takahashi-Alexander cash-flow model, calibrated per sub-strategy, logged to MLflow and registered in Unity Catalog, forecasts 12 quarters of calls, distributions and NAV, allocated to each LP for the liquidity forecast.",
    powers: [{ label: "Liquidity forecast", to: "/lp/cash" }],
    status: (c) => ({ live: c.unity_catalog, note: c.unity_catalog ? "Model in UC registry" : "Forecast table from local training run" }),
  },
  {
    name: "Delta Sharing",
    icon: Share2,
    what: "Live LP reporting without file transfers: one share whose dynamic views use current_recipient('investor_id'), so each LP recipient sees only its own capital accounts, cash flows and returns.",
    powers: [{ label: "Documents", to: "/lp/documents" }],
    status: (c) => ({ live: c.unity_catalog, note: c.unity_catalog ? "Shares per LP recipient" : "Configured in the bundle" }),
  },
  {
    name: "Databricks Apps + OBO auth",
    icon: KeyRound,
    what: "This React app and its FastAPI backend run as a Databricks App. On-behalf-of-user authorization means every query runs as the signed-in person.",
    powers: [{ label: "Persona switcher (local only)", to: "/gp/briefing" }],
    status: (c) => ({ live: c.unity_catalog, note: c.backend }),
  },
];

export default function Platform() {
  const { session } = useSession();
  const caps = session?.capabilities;
  const liveCount = caps ? CAPS.filter((c) => c.status(caps).live).length : 0;
  return (
    <div className="anim-fade">
      <PageHeader
        title="Platform"
        sub="Which Databricks capability powers each feature — and whether it is live in this deployment."
        chips={
          caps && (
            <>
              <Chip tone={session?.mode === "local" ? "warn" : "good"} icon={AppWindow}>
                Mode: {session?.mode}
              </Chip>
              <Chip>{liveCount} of {CAPS.length} capabilities live</Chip>
              <span className="text-[12px] text-fg-3">{caps.backend} · ops store: {caps.ops_store}</span>
            </>
          )
        }
      />
      <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3" data-testid="capabilities">
        {CAPS.map((c) => {
          const st = caps ? c.status(caps) : { live: false, note: "" };
          return (
            <Card key={c.name} className="flex flex-col">
              <div className="mb-2 flex items-start gap-3">
                <span className={cx("flex size-9 shrink-0 items-center justify-center rounded-lg", st.live ? "bg-accent-soft text-accent" : "bg-subtle text-fg-3")}>
                  <c.icon className="size-4.5" />
                </span>
                <div className="min-w-0 flex-1">
                  <div className="text-[13.5px] font-semibold">{c.name}</div>
                  <div className="mt-0.5 flex items-center gap-1.5 text-[11.5px]">
                    <span className={cx("size-1.5 rounded-full", st.live ? "bg-good" : "bg-warn")} />
                    <span className={st.live ? "text-good-fg" : "text-warn-fg"}>{st.live ? "Live" : "Local equivalent"}</span>
                    <span className="truncate text-fg-3">· {st.note}</span>
                  </div>
                </div>
              </div>
              <p className="flex-1 text-[12.5px] leading-relaxed text-fg-2">{c.what}</p>
              <div className="mt-3 flex flex-wrap gap-1.5">
                {c.powers.map((p) => (
                  <Link key={p.label} to={p.to} className="rounded-md border border-line px-2 py-0.5 text-[11.5px] text-fg-2 hover:border-line-strong hover:text-accent">
                    {p.label} →
                  </Link>
                ))}
              </div>
            </Card>
          );
        })}
      </div>
      <Card className="mt-4 flex items-center gap-3 bg-subtle shadow-none">
        <Boxes className="size-5 text-fg-3" />
        <p className="text-[12.5px] text-fg-2">Everything above is deployed by one Databricks Asset Bundle (databricks.yml): pipelines, jobs, the model, the Lakebase instance, the app and its permissions.</p>
      </Card>
    </div>
  );
}
