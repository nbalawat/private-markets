import { useNavigate } from "react-router-dom";
import { AtSign, BookOpen, Building2, Factory, FileText, Flag, Globe2, GraduationCap, Landmark, Layers, Library, LayoutDashboard, Network, Replace, Scale, ScrollText, Search, Sparkles, Type, Users, type LucideIcon } from "lucide-react";
import { useApi, useSession } from "@/app/session";
import { Chip, cx } from "@/components/ui";
import type { SemanticHit, SemanticReason, SemanticResult } from "@/lib/types";

export const TYPE_META: Record<string, { icon: LucideIcon; label: string; plural: string }> = {
  Fund: { icon: Layers, label: "Fund", plural: "Funds" },
  Loan: { icon: Landmark, label: "Loan", plural: "Loans" },
  Borrower: { icon: Building2, label: "Borrower", plural: "Borrowers" },
  Company: { icon: Factory, label: "Company", plural: "Companies" },
  Investor: { icon: Users, label: "Investor", plural: "Investors" },
  Sponsor: { icon: Flag, label: "Sponsor", plural: "Sponsors" },
  Sector: { icon: Globe2, label: "Sector", plural: "Sectors" },
  Country: { icon: Globe2, label: "Country", plural: "Countries" },
  Region: { icon: Globe2, label: "Region", plural: "Regions" },
  Index: { icon: Scale, label: "Benchmark", plural: "Benchmarks" },
  Document: { icon: FileText, label: "Board update", plural: "Board updates" },
  Metric: { icon: Library, label: "Metric", plural: "Metrics" },
  Term: { icon: BookOpen, label: "Glossary", plural: "Glossary" },
  Convention: { icon: Scale, label: "Convention", plural: "Conventions" },
  Academy: { icon: GraduationCap, label: "Academy", plural: "Academy" },
  Decision: { icon: ScrollText, label: "Decision", plural: "Decisions" },
  Screen: { icon: LayoutDashboard, label: "Screen", plural: "Screens" },
};

const REASON_ICON: Record<SemanticReason["kind"], LucideIcon> = {
  name: AtSign,
  concept: BookOpen,
  graph: Network,
  keyword: Type,
  synonym: Replace,
  meaning: Sparkles,
};

export const typeMeta = (t: string) => TYPE_META[t] ?? { icon: Search, label: t, plural: t };

/** Hybrid semantic search, scoped server-side to what the signed-in persona may see. */
export function useSemanticSearch(q: string, opts?: { types?: string; limit?: number; enabled?: boolean }) {
  const { side } = useSession();
  const p = new URLSearchParams({ q, side, limit: String(opts?.limit ?? 20) });
  if (opts?.types) p.set("types", opts.types);
  return useApi<SemanticResult>(q.trim().length >= 2 && opts?.enabled !== false ? `/api/search/semantic?${p}` : null, { staleTime: 5 * 60_000 });
}

/** What selecting a hit does: open its page (an LP's own investor record switches the investor view). */
export function useOpenHit() {
  const navigate = useNavigate();
  const { side, setInvestor } = useSession();
  return (h: SemanticHit) => {
    if (side === "lp" && h.doc_type === "Investor" && h.node_id) {
      setInvestor(h.node_id.split(":")[1]);
      navigate("/lp/briefing");
      return;
    }
    if (h.route) navigate(h.route);
  };
}

export function Interpretation({ r }: { r: SemanticResult }) {
  const it = r.interpretation;
  return (
    <div className="flex flex-wrap items-center gap-1.5 text-[12px] text-fg-3" data-testid="search-interpretation">
      {it.types.length > 0 && <Chip tone="accent">looking for {it.types.map((t) => typeMeta(t).plural.toLowerCase()).join(" via ")}</Chip>}
      {it.entities.slice(0, 3).map((e) => (
        <Chip key={e.doc_id} icon={AtSign} title={`${e.type} recognised in your search`}>
          {e.title}
        </Chip>
      ))}
      {it.synonyms.map((s) => (
        <Chip key={s.phrase} icon={Replace} title={`also searched: ${s.group.join(", ")}`}>
          “{s.phrase}” → {s.means}
        </Chip>
      ))}
      <span className="ml-auto inline-flex items-center gap-1.5" title={r.model ? `embedding model ${r.model}` : undefined}>
        {r.modes.join(" · ")} · {r.took_ms} ms
      </span>
      {r.note && (
        <div className="w-full rounded-md bg-warn-soft px-2 py-1 text-[11.5px] leading-snug text-warn-fg" data-testid="search-note">
          {r.note}
        </div>
      )}
    </div>
  );
}

export function Reasons({ reasons, compact }: { reasons: SemanticReason[]; compact?: boolean }) {
  return (
    <div className="flex flex-wrap gap-1" data-testid="hit-reasons">
      {reasons.slice(0, compact ? 2 : 6).map((x, i) => {
        const Icon = REASON_ICON[x.kind];
        if (x.kind === "graph" && x.path && !compact)
          return (
            <span key={i} className="inline-flex flex-wrap items-center gap-1 rounded-md border border-line bg-subtle px-1.5 py-0.5 text-[11.5px] text-fg-2" data-testid="hit-path">
              <Network className="size-3 text-accent" />
              {x.path.map(([a, e, b], k) => (
                <span key={k} className="inline-flex items-center gap-1">
                  {k === 0 && <span className="font-medium text-fg">{a}</span>}
                  <span className="text-fg-3">— {e} →</span>
                  <span className="font-medium text-fg">{b}</span>
                </span>
              ))}
            </span>
          );
        return (
          <Chip key={i} icon={Icon} tone={x.kind === "concept" || x.kind === "name" ? "accent" : "neutral"} className={cx(compact && "max-w-[220px] truncate")} title={x.text}>
            {x.text}
          </Chip>
        );
      })}
    </div>
  );
}
