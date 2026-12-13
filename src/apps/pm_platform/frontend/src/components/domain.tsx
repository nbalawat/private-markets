import type { ReactNode } from "react";
import { Link } from "react-router-dom";
import { ArrowRight } from "lucide-react";
import type { Insight } from "@/lib/types";
import { Card, Chip, cx, SEVERITY, SeverityChip } from "./ui";

export const STRATEGY_LABEL: Record<string, string> = { PRIVATE_EQUITY: "Private equity", PRIVATE_CREDIT: "Private credit", ALL: "Total programme" };

export function StrategyChip({ strategy, sub }: { strategy?: string | null; sub?: string | null }) {
  if (!strategy) return null;
  return (
    <span className="inline-flex items-center gap-1.5 text-[12px] text-fg-2">
      <span className="size-2 rounded-full" style={{ background: strategy === "PRIVATE_CREDIT" ? "var(--s2)" : "var(--s1)" }} aria-hidden />
      {sub ? sub.replace(/_/g, " ").toLowerCase().replace(/^\w/, (c) => c.toUpperCase()) : STRATEGY_LABEL[strategy] ?? strategy}
    </span>
  );
}

const GROUP_TEXT: Record<string, (n: number) => string> = {
  "NAV restated": (n) => `${n} funds restated a previously reported NAV; figures shown reflect the restatements.`,
  "Below public markets": (n) => `${n} funds trail their public-market benchmark (KS-PME below 0.90x).`,
  "Capital returned": (n) => `${n} funds have returned all paid-in capital (DPI at or above 1.00x).`,
};

/** Briefing cards. Insights sharing a rule (e.g. several "NAV restated") are folded into one card with links. */
export function InsightList({ insights, testId = "insights" }: { insights: Insight[]; testId?: string }) {
  const groups: { key: string; items: Insight[] }[] = [];
  for (const i of insights) {
    const g = groups.find((x) => x.key === i.title && x.items[0].severity === i.severity);
    if (g) g.items.push(i);
    else groups.push({ key: i.title, items: [i] });
  }
  return (
    <div className="space-y-2.5" data-testid={testId}>
      {groups.map((g) => {
        const first = g.items[0];
        const s = SEVERITY[first.severity] ?? SEVERITY.info;
        const bar = { bad: "bg-bad", warn: "bg-warn", good: "bg-good", info: "bg-fg-3/40", neutral: "bg-line", accent: "bg-accent" }[s.tone];
        if (g.items.length === 1)
          return (
            <Link key={first.id} to={first.link} data-testid="insight-card" className="group relative block overflow-hidden rounded-xl border border-line bg-surface p-3.5 pl-4.5 shadow-card transition-colors hover:border-line-strong">
              <span className={cx("absolute inset-y-0 left-0 w-1", bar)} aria-hidden />
              <div className="mb-1 flex items-center gap-2">
                <SeverityChip severity={first.severity} />
                <span className="text-[12.5px] font-semibold text-fg">{first.title}</span>
                <ArrowRight className="ml-auto size-3.5 text-fg-3 transition-transform group-hover:translate-x-0.5 group-hover:text-accent" />
              </div>
              <p className="text-[13px] leading-relaxed text-fg-2">{first.text}</p>
            </Link>
          );
        return (
          <div key={g.key} data-testid="insight-card" className="relative overflow-hidden rounded-xl border border-line bg-surface p-3.5 pl-4.5 shadow-card">
            <span className={cx("absolute inset-y-0 left-0 w-1", bar)} aria-hidden />
            <div className="mb-1.5 flex items-center gap-2">
              <SeverityChip severity={first.severity} />
              <span className="text-[12.5px] font-semibold text-fg">{first.title}</span>
              <Chip className="ml-auto">{g.items.length} funds</Chip>
            </div>
            <p className="mb-2 text-[13px] text-fg-2">{GROUP_TEXT[first.title]?.(g.items.length) ?? `${first.text} (+${g.items.length - 1} more)`}</p>
            <div className="flex flex-wrap gap-1.5">
              {g.items.map((i) => (
                <Link key={i.id} to={i.link} className="inline-flex items-center gap-1 rounded-md border border-line px-2 py-0.5 text-[12px] text-fg-2 hover:border-line-strong hover:text-accent">
                  {i.text.split(/ (restated|trails|has returned)/)[0]}
                  <ArrowRight className="size-3" />
                </Link>
              ))}
            </div>
          </div>
        );
      })}
    </div>
  );
}

export function SectionTitle({ children, right, id }: { children: ReactNode; right?: ReactNode; id?: string }) {
  return (
    <div className="mt-7 mb-3 flex items-center justify-between gap-3" id={id}>
      <h2 className="text-[14.5px] font-semibold tracking-tight text-fg">{children}</h2>
      {right}
    </div>
  );
}

export function RestatedChip() {
  return (
    <Chip tone="warn" title="A previously reported NAV for this period was restated">
      Restated
    </Chip>
  );
}

export { Card };
