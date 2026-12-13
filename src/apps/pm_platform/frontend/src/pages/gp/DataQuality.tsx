import { useApi } from "@/app/session";
import { DataTable } from "@/components/DataTable";
import { SectionTitle } from "@/components/domain";
import { KpiGrid, KpiTile } from "@/components/KpiTile";
import { Chip, EmptyState, ErrorState, PageHeader, PageSkeleton, StatusChip } from "@/components/ui";
import { controlLabel, dateTime, humanize, num } from "@/lib/format";

interface Control {
  run_at: string;
  control: string;
  domain: string;
  metric: number;
  threshold: number;
  status: string;
  detail: string;
}
interface GraphQ {
  edge_type: string;
  edges: number;
  dangling_src: number;
  dangling_dst: number;
  domain_range_violations: number;
  as_of_dates: number;
}

export default function DataQuality() {
  const q = useApi<{ scorecard: Control[]; graph_quality: GraphQ[] }>("/api/gp/data-quality");
  if (q.isLoading) return <PageSkeleton />;
  if (q.error) return <ErrorState error={q.error} onRetry={() => q.refetch()} />;
  const d = q.data!;
  const by = (s: string) => d.scorecard.filter((c) => c.status === s).length;
  const gIssues = d.graph_quality.reduce((a, g) => a + g.dangling_src + g.dangling_dst + g.domain_range_violations, 0);
  const totalEdges = d.graph_quality.reduce((a, g) => a + g.edges, 0);
  const run = d.scorecard[0]?.run_at;
  return (
    <div className="anim-fade">
      <PageHeader title="Data quality" sub="Lakeflow expectations and reconciliation controls from the latest pipeline run, plus knowledge-graph integrity." chips={run && <span className="text-[12px] text-fg-3">Last run {dateTime(run)}</span>} />
      <KpiGrid cols={5}>
        <KpiTile label="Controls" value={String(d.scorecard.length)} />
        <KpiTile label="Passing" value={<span className="text-good-fg">{by("PASS")}</span>} />
        <KpiTile label="Warnings" value={<span className={by("WARN") ? "text-warn-fg" : ""}>{by("WARN")}</span>} />
        <KpiTile label="Failing" value={<span className={by("FAIL") ? "text-bad-fg" : ""}>{by("FAIL")}</span>} foot={<span>block quarter close</span>} />
        <KpiTile label="Graph integrity" value={gIssues ? <span className="text-bad-fg">{gIssues} issues</span> : <span className="text-good-fg">Clean</span>} foot={<span>{num(totalEdges)} edges checked</span>} />
      </KpiGrid>
      <SectionTitle>Scorecard</SectionTitle>
      <DataTable
        testId="dq-scorecard"
        rows={d.scorecard}
        rowKey={(c) => c.control}
        filterable
        initialSort={{ key: "status", dir: "asc" }}
        exportName="dq-scorecard"
        rowClassName={(c) => (c.status === "FAIL" ? "bg-bad-soft/40" : undefined)}
        empty={<EmptyState title="No DQ run recorded" body="Run the pipeline to populate the scorecard." />}
        columns={[
          { key: "status", label: "Status", render: (c) => <StatusChip status={c.status} /> },
          { key: "control", label: "Control", render: (c) => <span className="font-medium">{controlLabel(c.control)}</span> },
          { key: "domain", label: "Domain", render: (c) => <Chip>{humanize(c.domain)}</Chip> },
          { key: "detail", label: "What it checks", render: (c) => <span className="text-fg-2">{c.detail}</span> },
          { key: "metric", label: "Observed", align: "right", render: (c) => num(c.metric, Number.isInteger(c.metric) ? 0 : 3) },
          { key: "threshold", label: "Threshold", align: "right", render: (c) => num(c.threshold, Number.isInteger(c.threshold) ? 0 : 3) },
        ]}
      />
      <SectionTitle>Knowledge-graph integrity</SectionTitle>
      <DataTable
        testId="graph-quality"
        rows={d.graph_quality}
        rowKey={(g) => g.edge_type}
        initialSort={{ key: "edges", dir: "desc" }}
        columns={[
          { key: "edge_type", label: "Edge type", render: (g) => <code className="text-[12px]">{g.edge_type}</code> },
          { key: "edges", label: "Edges", align: "right", render: (g) => num(g.edges) },
          { key: "as_of_dates", label: "Snapshots", align: "right" },
          { key: "dangling_src", label: "Dangling source", align: "right", render: (g) => <span className={g.dangling_src ? "text-bad-fg" : "text-fg-3"}>{g.dangling_src}</span> },
          { key: "dangling_dst", label: "Dangling target", align: "right", render: (g) => <span className={g.dangling_dst ? "text-bad-fg" : "text-fg-3"}>{g.dangling_dst}</span> },
          { key: "domain_range_violations", label: "Ontology violations", align: "right", render: (g) => <span className={g.domain_range_violations ? "text-bad-fg" : "text-fg-3"}>{g.domain_range_violations}</span> },
        ]}
      />
    </div>
  );
}
