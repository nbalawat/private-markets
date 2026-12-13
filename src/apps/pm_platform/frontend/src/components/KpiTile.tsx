import type { ReactNode } from "react";
import { Link } from "react-router-dom";
import { Sparkline } from "./charts";
import { Explain } from "./Explain";
import type { ExplainRef } from "@/lib/explain";
import { cx, Delta, Skeleton } from "./ui";

/** Stat tile contract: label (with definition popover), value (units), delta vs a named period, 12-pt sparkline. */
export function KpiTile({
  label,
  term,
  value,
  delta,
  deltaText,
  deltaSuffix = "QoQ",
  upIsGood = true,
  spark,
  foot,
  to,
  loading,
  testId,
  emphasis,
  source,
}: {
  label: string;
  term?: string;
  value: ReactNode;
  delta?: number | null;
  deltaText?: string;
  deltaSuffix?: string;
  upIsGood?: boolean;
  spark?: (number | null | undefined)[];
  foot?: ReactNode;
  to?: string;
  loading?: boolean;
  testId?: string;
  emphasis?: boolean;
  /** (metric, gold table, row grain) behind this number, for "Explain this number" */
  source?: ExplainRef | null;
}) {
  if (loading) return <Skeleton className="h-[104px] rounded-xl" />;
  const body = (
    <div
      data-testid={testId ?? "kpi"}
      data-source={source ? JSON.stringify({ metric: source.metric, table: source.table, key: source.key }) : undefined}
      className={cx(
        "group relative flex h-full min-h-[104px] flex-col justify-between rounded-xl border border-line bg-surface p-3.5 shadow-card transition-colors",
        to && "hover:border-line-strong",
        emphasis && "ring-1 ring-accent/20",
      )}
    >
      <div className="flex items-start justify-between gap-2">
        <span className="min-w-0 truncate text-[12px] font-medium text-fg-3">{term ? <Explain term={term} icon source={source}>{label}</Explain> : label}</span>
        {spark && (
          <span className="shrink-0">
            <Sparkline values={spark} width={60} height={22} />
          </span>
        )}
      </div>
      <div>
        <div className="text-[22px] leading-tight font-semibold tracking-[-0.02em] text-fg" data-testid="kpi-value">
          {value}
        </div>
        <div className="mt-0.5 flex min-h-[18px] flex-wrap items-center gap-x-2 text-[12px] text-fg-3">
          {delta !== undefined && deltaText && <Delta value={delta} text={deltaText} upIsGood={upIsGood} suffix={deltaSuffix} />}
          {foot}
        </div>
      </div>
    </div>
  );
  return to ? (
    <Link to={to} className="block h-full rounded-xl">
      {body}
    </Link>
  ) : (
    body
  );
}

export function KpiGrid({ children, cols = 6 }: { children: ReactNode; cols?: 3 | 4 | 5 | 6 }) {
  const c = { 3: "xl:grid-cols-3", 4: "xl:grid-cols-4", 5: "xl:grid-cols-5", 6: "xl:grid-cols-6" }[cols];
  return <div className={cx("mb-4 grid grid-cols-2 gap-3 md:grid-cols-3", c)}>{children}</div>;
}
