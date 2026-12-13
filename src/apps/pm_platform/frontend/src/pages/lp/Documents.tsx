import { Link, useSearchParams } from "react-router-dom";
import { ArrowRight, FileSpreadsheet, Inbox } from "lucide-react";
import { useApi } from "@/app/session";
import { SectionTitle, StrategyChip } from "@/components/domain";
import { Card, EmptyState, ErrorState, PageHeader, PageSkeleton, Segmented, useUrlState } from "@/components/ui";
import { date, money } from "@/lib/format";
import type { FundLatest, Notice } from "@/lib/types";
import { NoticeDrawer, NoticeRow } from "./Cash";

type Filter = "all" | "CAPITAL_CALL" | "DISTRIBUTION" | "QUARTERLY_REPORT" | "pending";

export default function Documents() {
  const q = useApi<Notice[]>("/api/lp/notices");
  const funds = useApi<{ funds: FundLatest[] }>("/api/lp/portfolio");
  const [filter, setFilter] = useUrlState<Filter>("type", "all");
  const [sp, setSp] = useSearchParams();
  const openId = sp.get("notice");

  if (q.isLoading) return <PageSkeleton />;
  if (q.error) return <ErrorState error={q.error} onRetry={() => q.refetch()} />;
  const all = [...(q.data ?? [])].sort((a, b) => (b.published_at ?? "").localeCompare(a.published_at ?? ""));
  const shown = all.filter((n) => (filter === "all" ? true : filter === "pending" ? !n.acknowledged_at : n.notice_type === filter));
  const open = all.find((n) => n.notice_id === openId);
  const setOpen = (n: Notice | null) =>
    setSp((p) => {
      const x = new URLSearchParams(p);
      if (n) x.set("notice", n.notice_id);
      else x.delete("notice");
      return x;
    });

  return (
    <div className="anim-fade">
      <PageHeader title="Documents & notices" sub="Every notice your GP has published, and your capital account statements per fund." />
      <div className="mb-3 flex flex-wrap items-center gap-2">
        <Segmented<Filter>
          value={filter}
          onChange={setFilter}
          options={[
            { id: "all", label: `All (${all.length})` },
            { id: "pending", label: `To acknowledge (${all.filter((n) => !n.acknowledged_at).length})` },
            { id: "CAPITAL_CALL", label: "Capital calls" },
            { id: "DISTRIBUTION", label: "Distributions" },
            { id: "QUARTERLY_REPORT", label: "Reports" },
          ]}
        />
      </div>
      <Card pad={false} className="divide-y divide-line overflow-hidden" data-testid="documents">
        {shown.length ? (
          shown.map((n) => <NoticeRow key={n.notice_id} n={n} onOpen={setOpen} />)
        ) : (
          <EmptyState icon={Inbox} title={all.length ? "Nothing in this view" : "No notices published yet"} body={all.length ? "Try another filter." : "When your GP publishes a capital call, distribution or quarterly report it appears here instantly."} />
        )}
      </Card>

      <SectionTitle>Capital account statements</SectionTitle>
      <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
        {(funds.data?.funds ?? []).map((f) => (
          <Link key={f.fund_id} to={`/lp/funds/${f.fund_id}#statements`} className="group flex items-center gap-3 rounded-xl border border-line bg-surface p-3.5 shadow-card hover:border-line-strong">
            <span className="flex size-9 items-center justify-center rounded-lg bg-subtle text-fg-3">
              <FileSpreadsheet className="size-4" />
            </span>
            <span className="min-w-0 flex-1">
              <span className="block truncate text-[13px] font-medium">{f.fund_name}</span>
              <span className="flex items-center gap-2 text-[12px] text-fg-3">
                <StrategyChip strategy={f.strategy} sub={f.sub_strategy} /> · latest {date(f.as_of_date)} · NAV {money(f.nav, f.fund_currency)}
              </span>
            </span>
            <ArrowRight className="size-4 text-fg-3 group-hover:text-accent" />
          </Link>
        ))}
      </div>
      {open && <NoticeDrawer n={open} onClose={() => setOpen(null)} />}
    </div>
  );
}
