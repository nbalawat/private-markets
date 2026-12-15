import { useEffect, useState } from "react";
import { ArrowRight, ChevronDown, Network, Search as SearchIcon, ShieldCheck, Sparkles } from "lucide-react";
import { useSession } from "@/app/session";
import { useUi } from "@/app/ui-state";
import { Interpretation, Reasons, typeMeta, useOpenHit, useSemanticSearch } from "@/components/SemanticSearch";
import { Button, Card, Chip, cx, EmptyState, ErrorState, PageHeader, Skeleton, useUrlState } from "@/components/ui";
import type { SemanticHit } from "@/lib/types";

const EXAMPLES: Record<"gp" | "lp", string[]> = {
  gp: ["loans close to breaching covenants", "loans of halcyon crest capital solutions fund i", "money multiple", "board asked for a revised operating plan", "investors in halcyon crest capital solutions fund i", "where do I approve a capital call"],
  lp: ["what do I actually own underneath my funds", "healthcare companies", "dry powder", "how do we compare to public markets", "how much cash will I need next quarter"],
};

function Hit({ h }: { h: SemanticHit }) {
  const open = useOpenHit();
  const [expanded, setExpanded] = useState(false);
  const m = typeMeta(h.doc_type);
  const Icon = m.icon;
  const canOpen = !!h.route;
  return (
    <Card pad={false} className="group overflow-hidden" data-testid="search-hit" data-doc={h.doc_id}>
      <button
        type="button"
        onClick={() => (canOpen ? open(h) : setExpanded((v) => !v))}
        className="flex w-full items-start gap-3 px-4 pt-3 text-left focus-visible:outline-none"
      >
        <span className="mt-0.5 flex size-7 shrink-0 items-center justify-center rounded-lg bg-subtle text-fg-2">
          <Icon className="size-4" />
        </span>
        <span className="min-w-0 flex-1">
          <span className="flex flex-wrap items-center gap-2">
            <span className="truncate text-[14px] font-semibold text-fg group-hover:text-accent">{h.title}</span>
            <Chip>{m.label}</Chip>
            {h.subtitle && <span className="truncate text-[12px] text-fg-3">{h.subtitle}</span>}
          </span>
          <span className="mt-1 block text-[13px] leading-relaxed text-fg-2">{h.snippet}</span>
        </span>
        {canOpen ? <ArrowRight className="mt-1 size-4 shrink-0 text-fg-3 group-hover:text-accent" /> : <ChevronDown className={cx("mt-1 size-4 shrink-0 text-fg-3 transition", expanded && "rotate-180")} />}
      </button>
      <div className="flex flex-wrap items-center gap-2 px-4 pb-3 pt-2 pl-14">
        <Reasons reasons={h.reasons} />
        {h.detail && canOpen && (
          <button type="button" className="text-[11.5px] text-fg-3 underline-offset-2 hover:text-accent hover:underline" onClick={() => setExpanded((v) => !v)}>
            {expanded ? "hide definition" : "read definition"}
          </button>
        )}
      </div>
      {expanded && h.detail && (
        <div className="border-t border-line bg-subtle/60 px-4 py-3 pl-14 text-[13px] leading-relaxed text-fg-2" data-testid="hit-detail">
          {h.detail}
          <div className="mt-2 text-[11.5px] text-fg-3">Source: {h.source}</div>
        </div>
      )}
    </Card>
  );
}

/** Full-page semantic search: keywords + meaning + the knowledge graph, scoped to the persona's entitlements. */
export default function SearchPage() {
  const { side } = useSession();
  const { openAsk } = useUi();
  const [q, setQ] = useUrlState<string>("q", "");
  const [types, setTypes] = useUrlState<string>("types", "");
  const [draft, setDraft] = useState(q);
  useEffect(() => setDraft(q), [q]);
  useEffect(() => {
    const t = setTimeout(() => draft.trim() !== q && setQ(draft.trim() || null), 300);
    return () => clearTimeout(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [draft]);
  const all = useSemanticSearch(q, { limit: 50 });
  const res = useSemanticSearch(q, { types, limit: 50, enabled: !!types });
  const data = types ? res.data : all.data;
  const loading = types ? res.isLoading : all.isLoading;
  const error = types ? res.error : all.error;
  const counts = all.data?.counts ?? {};

  return (
    <div className="mx-auto max-w-[920px]">
      <PageHeader
        eyebrow="Search"
        title="Find anything"
        sub="Names, ids, plain-English questions and relationships. Keywords, meaning and the knowledge graph, limited to what you are entitled to see."
      />
      <div className="mb-3 flex items-center gap-2.5 rounded-xl border border-line bg-surface px-4 shadow-card focus-within:border-accent">
        <SearchIcon className="size-4 text-fg-3" />
        <input
          autoFocus
          value={draft}
          onChange={(e) => setDraft(e.target.value)}
          onKeyDown={(e) => e.key === "Enter" && setQ(draft.trim() || null)}
          placeholder={side === "gp" ? "e.g. loans close to breaching covenants" : "e.g. what do I own underneath my funds"}
          className="h-12 flex-1 bg-transparent text-[15px] text-fg outline-none placeholder:text-fg-3 focus:outline-none focus-visible:outline-none focus-visible:ring-0"
          data-testid="search-input"
          aria-label="Search"
        />
        {q && (
          <Button variant="ghost" size="sm" onClick={() => openAsk(q)}>
            <Sparkles className="size-3.5" /> Ask
          </Button>
        )}
      </div>

      {!q ? (
        <Card>
          <div className="mb-2 text-[13px] font-medium text-fg">Try</div>
          <div className="flex flex-wrap gap-2">
            {EXAMPLES[side].map((e) => (
              <button key={e} type="button" onClick={() => setQ(e)} className="rounded-lg border border-line bg-subtle px-2.5 py-1 text-[12.5px] text-fg-2 hover:border-accent hover:text-accent">
                {e}
              </button>
            ))}
          </div>
          <div className="mt-4 grid gap-3 text-[12.5px] text-fg-3 sm:grid-cols-3">
            <div className="flex gap-2"><SearchIcon className="size-4 shrink-0" /> Exact names and ids always win: funds, loans, borrowers, companies.</div>
            <div className="flex gap-2"><Sparkles className="size-4 shrink-0" /> Plain-English questions match by meaning and by the domain vocabulary.</div>
            <div className="flex gap-2"><Network className="size-4 shrink-0" /> “Loans of …”, “investors in …”: answered by walking the knowledge graph.</div>
          </div>
        </Card>
      ) : error ? (
        <ErrorState error={error} />
      ) : loading || !data ? (
        <div className="space-y-2">
          {[0, 1, 2, 3].map((i) => <Skeleton key={i} className="h-20 w-full rounded-xl" />)}
        </div>
      ) : (
        <>
          <div className="mb-3 space-y-2">
            <Interpretation r={data} />
            <div className="flex flex-wrap gap-1.5" data-testid="search-facets">
              <button type="button" onClick={() => setTypes(null)} className={cx("rounded-lg border px-2.5 py-1 text-[12px]", !types ? "border-accent bg-accent-soft text-accent" : "border-line text-fg-2 hover:border-accent")}>
                All <span className="text-fg-3">{all.data?.total ?? ""}</span>
              </button>
              {Object.entries(counts).map(([t, n]) => (
                <button key={t} type="button" onClick={() => setTypes(types === t ? null : t)} className={cx("rounded-lg border px-2.5 py-1 text-[12px]", types === t ? "border-accent bg-accent-soft text-accent" : "border-line text-fg-2 hover:border-accent")}>
                  {typeMeta(t).plural} <span className="text-fg-3">{n}</span>
                </button>
              ))}
            </div>
          </div>
          {data.results.length === 0 ? (
            <Card>
              <EmptyState
                icon={ShieldCheck}
                title="Nothing you can see matches"
                body="Search only covers what you are entitled to. For an analytical question (totals, rankings, comparisons), ask instead."
                action={<Button onClick={() => openAsk(q)}><Sparkles className="size-3.5" /> Ask “{q}”</Button>}
              />
            </Card>
          ) : (
            <div className="space-y-2" data-testid="search-results">
              {data.results.map((h) => <Hit key={h.doc_id} h={h} />)}
            </div>
          )}
        </>
      )}
    </div>
  );
}
