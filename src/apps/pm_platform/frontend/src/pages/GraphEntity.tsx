import { Link, useParams } from "react-router-dom";
import { ArrowLeft, ArrowRight, Network, Sparkles } from "lucide-react";
import { useApi, useSession } from "@/app/session";
import { useUi } from "@/app/ui-state";
import { BarList } from "@/components/charts";
import { Button, Card, CardTitle, Chip, EmptyState, ErrorState, PageHeader, PageSkeleton } from "@/components/ui";
import { humanize, money, pct } from "@/lib/format";
import type { LpExposure, Neighbor } from "@/lib/types";

/** GP-internal knowledge never shown in the LP portal (e.g. portfolio-monitoring board updates linked via DESCRIBES). */
const LP_HIDDEN_TYPES = new Set(["Document"]);
const LP_HIDDEN_EDGES = new Set(["DESCRIBES"]);
const lpVisible = (n: Neighbor) => !LP_HIDDEN_TYPES.has(n.neighbor_type) && !LP_HIDDEN_EDGES.has(n.edge_type);

function link(side: "lp" | "gp", n: Neighbor): string {
  const [type, key] = [n.neighbor_type, n.neighbor_id.slice(n.neighbor_id.indexOf(":") + 1)];
  if (side === "gp") {
    if (type === "Fund") return `/gp/funds/${key}`;
    if (type === "Loan") return `/gp/credit/loans/${key}`;
    if (type === "Investor") return `/gp/investors/${key}`;
  } else if (type === "Fund") return `/lp/funds/${key}`;
  return `/${side}/graph/${encodeURIComponent(n.neighbor_id)}`;
}

/** Knowledge-graph explorer: one entity and its one-hop neighbourhood (kg.neighbors). */
export default function GraphEntity() {
  const { nodeId = "" } = useParams();
  const id = decodeURIComponent(nodeId);
  const { side } = useSession();
  const { openAsk } = useUi();
  const q = useApi<{ neighbors: Neighbor[]; sql: string }>(`/api/graph/neighbors?node_id=${encodeURIComponent(id)}`);
  const search = useApi<{ node_id: string; label: string; node_type: string }[]>(`/api/search?q=${encodeURIComponent(id.split(":")[1] ?? id)}`);
  const exposure = useApi<LpExposure>(side === "lp" ? "/api/lp/exposure" : null);
  const type = id.split(":")[0];
  if (side === "lp" && LP_HIDDEN_TYPES.has(type))
    return <EmptyState title="Not available in the LP portal" body="This item is internal to the manager. Ask your investor-relations contact if you need more detail." />;
  if (q.isLoading) return <PageSkeleton />;
  if (q.error) return <ErrorState error={q.error} onRetry={() => q.refetch()} />;
  const me = (search.data ?? []).find((h) => h.node_id === id);
  const ns = side === "lp" ? q.data!.neighbors.filter(lpVisible) : q.data!.neighbors;
  const key = id.slice(id.indexOf(":") + 1);
  const mine = side === "lp" ? (exposure.data?.look_through ?? []).filter((r) => r.asset_id === key) : [];
  const myLookThrough = mine.reduce((a, r) => a + (r.look_through_usd ?? 0), 0);
  const groups = ns.reduce<Record<string, Neighbor[]>>((a, n) => {
    (a[`${n.direction === "in" ? "← " : ""}${n.edge_type}${n.direction === "out" ? " →" : ""}`] ??= []).push(n);
    return a;
  }, {});
  const money_ = ns.filter((n) => n.amount_usd !== null && n.amount_usd > 0).sort((a, b) => (b.amount_usd ?? 0) - (a.amount_usd ?? 0));
  const total = money_.reduce((a, n) => a + (n.amount_usd ?? 0), 0);
  const loans = ns.filter((n) => n.neighbor_type === "Loan");

  return (
    <div className="anim-fade">
      <button onClick={() => history.back()} className="mb-2 inline-flex items-center gap-1 text-[12px] text-fg-3 hover:text-fg">
        <ArrowLeft className="size-3" /> Back
      </button>
      <PageHeader
        eyebrow={
          <span className="inline-flex items-center gap-1.5">
            <Network className="size-3.5" /> Knowledge graph · {type}
          </span>
        }
        title={me?.label ?? id.split(":")[1]}
        chips={
          <>
            <Chip>{id}</Chip>
            <Chip>{ns.length} connections</Chip>
            {total > 0 && <Chip title="Sum of edge amounts: the whole asset / position, not your share">{money(total)} {side === "lp" ? "asset value" : "linked value"}</Chip>}
            {side === "lp" && mine.length > 0 && (
              <Chip tone="accent" title="Your share of this asset through the funds you hold">
                <span data-testid="graph-look-through">Your look-through {money(myLookThrough)}</span>
              </Chip>
            )}
          </>
        }
        right={
          <Button icon={Sparkles} onClick={() => openAsk(type === "Sponsor" ? "Which sponsors are we most exposed to?" : side === "lp" ? "What is my look-through exposure by sector?" : `Which LPs are most exposed to ${me?.label ?? ""}?`)}>
            Ask
          </Button>
        }
      />
      {loans.length > 0 && side === "gp" && (
        <Card className="mb-4">
          <CardTitle title="Loans to this borrower" sub="Open the Borrower 360" />
          <div className="flex flex-wrap gap-2">
            {loans.map((l) => (
              <Link key={l.neighbor_id} to={link(side, l)} className="inline-flex items-center gap-1.5 rounded-lg border border-line px-3 py-1.5 text-[12.5px] font-medium hover:border-line-strong hover:text-accent">
                {l.neighbor_label} <span className="text-fg-3">{humanize(l.properties.facility_type)}</span> <ArrowRight className="size-3.5" />
              </Link>
            ))}
          </div>
        </Card>
      )}
      <div className="grid gap-4 lg:grid-cols-[minmax(0,1fr)_minmax(0,1fr)]">
        {money_.length > 0 && (
          <Card>
            <CardTitle title="Largest linked exposures" sub="Edge amount in USD, latest snapshot" />
            <BarList items={money_.slice(0, 12).map((n) => ({ key: n.neighbor_id, label: n.neighbor_label, value: n.amount_usd ?? 0, sub: n.neighbor_type }))} format={(v) => money(v)} limit={8} />
          </Card>
        )}
        <Card className={money_.length ? "" : "lg:col-span-2"}>
          <CardTitle title="Relationships" sub="One hop in each direction" />
          {ns.length ? (
            <div className="space-y-3">
              {Object.entries(groups).map(([edge, items]) => (
                <div key={edge}>
                  <div className="mb-1 text-[11px] font-medium tracking-wider text-fg-3 uppercase">
                    {edge.replace(/_/g, " ")} · {items.length}
                  </div>
                  <div className="divide-y divide-line rounded-lg border border-line">
                    {items.slice(0, 25).map((n) => (
                      <Link key={n.neighbor_id + edge} to={link(side, n)} className="flex items-center gap-2 px-3 py-1.5 text-[12.5px] hover:bg-hover">
                        <Chip>{n.neighbor_type}</Chip>
                        <span className="flex-1 truncate">{n.neighbor_label}</span>
                        {n.amount_usd !== null && <span className="tnum text-fg-2">{money(n.amount_usd)}</span>}
                        {n.share !== null && <span className="w-14 text-right text-[11.5px] tnum text-fg-3">{pct(n.share)}</span>}
                      </Link>
                    ))}
                    {items.length > 25 && <div className="px-3 py-1.5 text-[12px] text-fg-3">+{items.length - 25} more</div>}
                  </div>
                </div>
              ))}
            </div>
          ) : (
            <EmptyState title="No visible connections" body="Either the entity has no edges, or they lead to investors you are not entitled to see." />
          )}
        </Card>
      </div>
    </div>
  );
}
