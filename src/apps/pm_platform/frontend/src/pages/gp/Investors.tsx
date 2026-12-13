import { useNavigate } from "react-router-dom";
import { useApi } from "@/app/session";
import { DataTable } from "@/components/DataTable";
import { KpiGrid, KpiTile } from "@/components/KpiTile";
import { Chip, ErrorState, PageHeader, PageSkeleton, Segmented, useUrlState } from "@/components/ui";
import { humanize, money } from "@/lib/format";

interface Inv {
  investor_id: string;
  investor_name: string | null;
  investor_type: string;
  region: string;
  relationship_manager: string;
  nav_usd: number;
  unfunded_usd: number;
  total_exposure_usd: number;
  calls_ltm_usd: number;
  distributions_ltm_usd: number;
}

export default function Investors() {
  const q = useApi<Inv[]>("/api/gp/investors");
  const nav = useNavigate();
  const [region, setRegion] = useUrlState<string>("region", "all");
  if (q.isLoading) return <PageSkeleton />;
  if (q.error) return <ErrorState error={q.error} onRetry={() => q.refetch()} />;
  const all = q.data!;
  const regions = [...new Set(all.map((i) => i.region).filter(Boolean))].sort();
  const rows = all.filter((i) => region === "all" || i.region === region);
  const sum = (k: keyof Inv) => rows.reduce((a, r) => a + (Number(r[k]) || 0), 0);
  return (
    <div className="anim-fade">
      <PageHeader title="Investors" sub="Every LP with its exposure and cash-flow activity. Click for the LP 360." right={<Chip>{rows.length} investors</Chip>} />
      <KpiGrid cols={4}>
        <KpiTile label="LP NAV" term="nav_usd" value={money(sum("nav_usd"))} />
        <KpiTile label="Unfunded" term="unfunded_usd" value={money(sum("unfunded_usd"))} />
        <KpiTile label="Calls (LTM)" term="calls_ltm_usd" value={money(sum("calls_ltm_usd"))} />
        <KpiTile label="Distributions (LTM)" term="distributions_ltm_usd" value={money(sum("distributions_ltm_usd"))} />
      </KpiGrid>
      <DataTable
        testId="investors"
        rows={rows}
        rowKey={(i) => i.investor_id}
        onRowClick={(i) => nav(`/gp/investors/${i.investor_id}`)}
        filterable
        filterPlaceholder="Filter investors…"
        urlKey="inv"
        initialSort={{ key: "total_exposure_usd", dir: "desc" }}
        exportName="investors"
        toolbar={<Segmented value={region} onChange={setRegion} options={[{ id: "all", label: "All regions" }, ...regions.map((r) => ({ id: r, label: r }))]} size="sm" />}
        columns={[
          { key: "investor_name", label: "Investor", render: (i) => <div><div className="font-medium">{i.investor_name ?? "GP commitment"}</div><div className="text-[11.5px] text-fg-3">{i.investor_id} · {humanize(i.investor_type)}</div></div> },
          { key: "region", label: "Region", hideBelow: "md" },
          { key: "relationship_manager", label: "Relationship manager", hideBelow: "xl", render: (i) => <span className="text-fg-2">{i.relationship_manager}</span> },
          { key: "nav_usd", label: "NAV", term: "nav_usd", align: "right", render: (i) => money(i.nav_usd) },
          { key: "unfunded_usd", label: "Unfunded", term: "unfunded_usd", align: "right", render: (i) => money(i.unfunded_usd) },
          { key: "total_exposure_usd", label: "Exposure", term: "exposure_usd", align: "right", render: (i) => money(i.total_exposure_usd) },
          { key: "calls_ltm_usd", label: "Calls LTM", term: "calls_ltm_usd", align: "right", render: (i) => money(i.calls_ltm_usd), hideBelow: "lg" },
          { key: "distributions_ltm_usd", label: "Dist. LTM", term: "distributions_ltm_usd", align: "right", render: (i) => money(i.distributions_ltm_usd), hideBelow: "lg" },
        ]}
      />
    </div>
  );
}
