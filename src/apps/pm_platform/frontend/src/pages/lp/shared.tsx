import { useApi, useSession } from "@/app/session";
import { src, withExplain } from "@/lib/explain";
import { irrReason } from "@/lib/reasons";
import { useNavigate } from "react-router-dom";
import type { Column } from "@/components/DataTable";
import { DataTable } from "@/components/DataTable";
import { StrategyChip } from "@/components/domain";
import { Chip, Reason } from "@/components/ui";
import { money, mult, pct } from "@/lib/format";
import type { FundLatest } from "@/lib/types";

export function lpFundColumns(): Column<FundLatest>[] {
  return [
    {
      key: "fund_name",
      label: "Fund",
      render: (f) => (
        <div className="min-w-0">
          <div className="truncate font-medium">{f.fund_name}</div>
          <div className="flex items-center gap-2 text-[11.5px] text-fg-3">
            <StrategyChip strategy={f.strategy} sub={f.sub_strategy} /> · {f.vintage_year}
          </div>
        </div>
      ),
      width: "30%",
    },
    { key: "commitment", label: "Commitment", term: "commitment", align: "right", render: (f) => money(f.commitment, f.fund_currency), hideBelow: "lg" },
    { key: "paid_in", label: "Paid-in", term: "paid_in", align: "right", render: (f) => money(f.paid_in, f.fund_currency), hideBelow: "xl" },
    { key: "distributed", label: "Distributed", term: "distributed", align: "right", render: (f) => money(f.distributed, f.fund_currency), hideBelow: "xl" },
    { key: "nav", label: "NAV", term: "nav", align: "right", render: (f) => money(f.nav, f.fund_currency) },
    { key: "unfunded", label: "Unfunded", term: "unfunded", align: "right", render: (f) => money(f.unfunded, f.fund_currency), hideBelow: "lg" },
    { key: "tvpi", label: "TVPI", term: "tvpi", align: "right", render: (f) => mult(f.tvpi) },
    { key: "dpi", label: "DPI", term: "dpi", align: "right", render: (f) => mult(f.dpi) },
    { key: "irr", label: "Net IRR", term: "irr", align: "right", render: (f) => (f.irr == null ? <Reason why={irrReason(f as unknown as Record<string, unknown>)} /> : pct(f.irr)) },
    {
      key: "ks_pme",
      label: "KS-PME",
      term: "ks_pme",
      align: "right",
      render: (f) => (
        <span className="inline-flex items-center gap-1.5">
          {f.ks_pme !== null && f.ks_pme < 1 && <Chip tone="warn">trails</Chip>}
          {mult(f.ks_pme)}
        </span>
      ),
    },
  ];
}

/** The LP investor in scope (switcher selection, else the persona's default investor from the briefing). */
export function useLpInvestorId(): string | null {
  const { investor } = useSession();
  const b = useApi<{ investor_id: string }>(investor ? null : "/api/lp/briefing");
  return investor ?? b.data?.investor_id ?? null;
}

export function LpFundsTable({ funds, testId }: { funds: FundLatest[]; testId?: string }) {
  const nav = useNavigate();
  const inv = useLpInvestorId();
  const cols = inv ? withExplain<FundLatest, Column<FundLatest>>(lpFundColumns(), ["nav", "paid_in", "distributed", "unfunded", "commitment", "tvpi", "dpi", "irr", "ks_pme"], (m, f: FundLatest) => src.lpFund(m, inv, f.fund_id, f.as_of_date, f.fund_name)) : lpFundColumns();
  return (
    <DataTable
      testId={testId}
      rows={funds}
      columns={cols}
      rowKey={(f) => f.fund_id}
      onRowClick={(f) => nav(`/lp/funds/${f.fund_id}`)}
      initialSort={{ key: "nav", dir: "desc" }}
      exportName="my-funds"
    />
  );
}
