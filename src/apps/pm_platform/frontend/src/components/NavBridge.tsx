import { useMemo, useState, type ReactNode } from "react";
import { ChartFrame, Waterfall, type WaterfallStep } from "./charts";
import { RestatedChip } from "./domain";
import { cx } from "./ui";
import { money, pct, quarterShort } from "@/lib/format";
import type { NavBridgeRow, Restatement } from "@/lib/types";

export const BRIDGE_TERMS: Record<string, string> = {
  begin: "begin_nav",
  contributions: "contributions",
  distributions: "distributions",
  gross_value_change: "gross_value_change",
  fees_and_expenses: "fees_and_expenses",
  carried_interest_change: "carried_interest_change",
  other: "other",
  end: "end_nav",
};

export function bridgeSteps(r: NavBridgeRow): WaterfallStep[] {
  return [
    { key: "begin", label: "Opening NAV", value: r.begin_nav, total: true },
    { key: "contributions", label: "Contributions", value: r.contributions },
    { key: "distributions", label: "Distributions", value: -Math.abs(r.distributions) },
    { key: "gross_value_change", label: "Value change", value: r.gross_value_change },
    { key: "fees_and_expenses", label: "Fees & exp.", value: r.fees_and_expenses },
    { key: "carried_interest_change", label: "Carry", value: r.carried_interest_change },
    ...(Math.abs(r.other) > Math.abs(r.begin_nav) * 1e-4 ? [{ key: "other", label: "Other", value: r.other }] : []),
    { key: "end", label: "Closing NAV", value: r.end_nav, total: true },
  ];
}

/** NAV bridge waterfall with a quarter picker; clicking a component bar calls onSelect (drill to what drove it). */
export function NavBridge({
  rows,
  restatements,
  ccy,
  onSelect,
  quarterParam,
  setQuarterParam,
  extra,
}: {
  rows: NavBridgeRow[];
  restatements?: Restatement[];
  ccy: string;
  onSelect: (row: NavBridgeRow, step: WaterfallStep) => void;
  quarterParam?: string | null;
  setQuarterParam?: (q: string | null) => void;
  extra?: ReactNode;
}) {
  const sorted = useMemo(() => [...rows].sort((a, b) => a.as_of_date.localeCompare(b.as_of_date)), [rows]);
  const [localQ, setLocalQ] = useState<string | null>(null);
  const qSel = quarterParam ?? localQ ?? sorted[sorted.length - 1]?.as_of_date;
  const setQ = (q: string) => (setQuarterParam ? setQuarterParam(q) : setLocalQ(q));
  const row = sorted.find((r) => r.as_of_date === qSel) ?? sorted[sorted.length - 1];
  const [sel, setSel] = useState<string | null>(null);
  const restated = new Set((restatements ?? []).filter((r) => r.was_restated).map((r) => r.period_end_date.slice(0, 10)));
  if (!row) return null;
  const steps = bridgeSteps(row);
  const change = row.end_nav - row.begin_nav;
  // the largest negative *performance* driver (cash in/out moves NAV but is not performance)
  const biggestNeg = [...steps].filter((s) => !s.total && s.key !== "contributions" && s.key !== "distributions").sort((a, b) => a.value - b.value)[0];

  return (
    <ChartFrame
      testId="nav-bridge"
      title={
        <span className="inline-flex items-center gap-2">
          NAV bridge · {quarterShort(row.as_of_date)}
          {restated.has(row.as_of_date.slice(0, 10)) && <RestatedChip />}
        </span>
      }
      sub={
        <>
          NAV {change >= 0 ? "rose" : "fell"} <strong className="font-semibold text-fg tnum">{money(Math.abs(change), ccy)}</strong> ({pct(row.begin_nav ? change / row.begin_nav : null)}) from {money(row.begin_nav, ccy)} to {money(row.end_nav, ccy)}
          {row.quarterly_net_return_modified_dietz !== null && <> · net return {pct(row.quarterly_net_return_modified_dietz)}</>}
          {biggestNeg && biggestNeg.value < 0 && (
            <>
              {" "}
              · largest negative driver: <button className="font-medium text-accent hover:underline" onClick={() => { setSel(biggestNeg.key); onSelect(row, biggestNeg); }}>{biggestNeg.label.toLowerCase()} {money(biggestNeg.value, ccy)}</button>
            </>
          )}
        </>
      }
      table={{ columns: [{ key: "label", label: "Component" }, { key: "value", label: "Amount", fmt: (v) => money(v as number, ccy) }], rows: steps as unknown as Record<string, unknown>[] }}
      right={extra}
    >
      <div className="mb-2 flex gap-1 overflow-x-auto pb-1" role="tablist" aria-label="Quarter">
        {sorted.slice(-12).map((r) => (
          <button
            key={r.as_of_date}
            role="tab"
            aria-selected={r.as_of_date === row.as_of_date}
            onClick={() => {
              setSel(null);
              setQ(r.as_of_date);
            }}
            className={cx(
              "relative shrink-0 rounded-md px-2 py-1 text-[11.5px] font-medium tnum",
              r.as_of_date === row.as_of_date ? "bg-accent-soft text-accent" : "text-fg-3 hover:bg-hover hover:text-fg",
            )}
          >
            {quarterShort(r.as_of_date)}
            {restated.has(r.as_of_date.slice(0, 10)) && <span className="absolute top-0.5 right-0.5 size-1.5 rounded-full bg-warn" title="Restated" />}
          </button>
        ))}
      </div>
      <Waterfall
        steps={steps}
        format={(v) => money(v, ccy)}
        selected={sel}
        onSelect={(s) => {
          setSel(s.key);
          onSelect(row, s);
        }}
      />
      <div className="mt-1 flex items-center gap-4 text-[11.5px] text-fg-2">
        <span className="inline-flex items-center gap-1.5">
          <span className="size-2.5 rounded-[3px] bg-[var(--s1)]" /> Increase
        </span>
        <span className="inline-flex items-center gap-1.5">
          <span className="size-2.5 rounded-[3px] bg-[var(--s8)]" /> Decrease
        </span>
        <span className="inline-flex items-center gap-1.5">
          <span className="size-2.5 rounded-[3px] bg-fg-3" /> NAV
        </span>
        <span className="ml-auto text-fg-3">Click a bar to see what drove it</span>
      </div>
    </ChartFrame>
  );
}
