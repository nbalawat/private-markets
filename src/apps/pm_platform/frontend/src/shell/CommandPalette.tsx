import { useEffect, useMemo, useState } from "react";
import { createPortal } from "react-dom";
import { useNavigate } from "react-router-dom";
import { Command } from "cmdk";
import { useQuery } from "@tanstack/react-query";
import { ArrowRight, Building2, CircleDollarSign, Factory, Flag, Globe2, HandCoins, Keyboard, Landmark, Layers, MessageSquarePlus, Moon, Search, Sparkles, UserRound, Users, Workflow, type LucideIcon } from "lucide-react";
import { navFor } from "@/app/nav";
import { useSession } from "@/app/session";
import { useUi } from "@/app/ui-state";
import { Kbd, Spinner } from "@/components/ui";
import { apiGet } from "@/lib/api";
import type { SearchHit } from "@/lib/types";

const TYPE_ICON: Record<string, LucideIcon> = {
  Fund: Layers,
  Company: Factory,
  Borrower: Building2,
  Sponsor: Flag,
  Investor: Users,
  Sector: Globe2,
  Loan: Landmark,
  Country: Globe2,
};

interface Item {
  id: string;
  label: string;
  hint?: string;
  icon: LucideIcon;
  keywords?: string;
  run: () => void;
}

function useDebounced<T>(v: T, ms: number) {
  const [d, setD] = useState(v);
  useEffect(() => {
    const t = setTimeout(() => setD(v), ms);
    return () => clearTimeout(t);
  }, [v, ms]);
  return d;
}

function match(it: Item, q: string): boolean {
  if (!q) return true;
  const hay = `${it.label} ${it.keywords ?? ""} ${it.hint ?? ""}`.toLowerCase();
  return q
    .toLowerCase()
    .split(/\s+/)
    .filter(Boolean)
    .every((w) => hay.includes(w));
}

/** ⌘K: pages, actions and knowledge-graph entities; anything else falls through to Ask. */
export function CommandPalette() {
  const { paletteOpen, setPaletteOpen, openAsk, setHelpOpen } = useUi();
  const { side, persona, toggleTheme, session, setPersona, setInvestor } = useSession();
  const navigate = useNavigate();
  const [q, setQ] = useState("");
  const dq = useDebounced(q.trim(), 140);

  const search = useQuery({
    queryKey: ["search", persona, dq],
    queryFn: ({ signal }) => apiGet<SearchHit[]>(`/api/search?q=${encodeURIComponent(dq)}`, signal),
    enabled: paletteOpen && dq.length >= 2,
    staleTime: 60_000,
  });

  useEffect(() => {
    if (!paletteOpen) setQ("");
  }, [paletteOpen]);

  const close = () => setPaletteOpen(false);
  const go = (to: string) => () => {
    close();
    navigate(to);
  };

  const pages: Item[] = navFor(side).map((n) => ({ id: `page:${n.to}`, label: n.label, icon: n.icon, keywords: n.keywords, hint: n.key ? `G ${n.key.toUpperCase()}` : undefined, run: go(n.to) }));

  const actions: Item[] = useMemo(() => {
    const a: Item[] = [];
    if (side === "gp") {
      a.push({ id: "act:call", label: "New capital call", icon: HandCoins, keywords: "issue notice wizard batch", run: go("/gp/operations?tab=notices&new=CAPITAL_CALL") });
      a.push({ id: "act:dist", label: "New distribution", icon: CircleDollarSign, keywords: "issue notice wizard batch", run: go("/gp/operations?tab=notices&new=DISTRIBUTION") });
      a.push({ id: "act:approvals", label: "Review approvals", icon: Workflow, keywords: "four eyes approve publish pending", run: go("/gp/operations?tab=notices") });
      a.push({ id: "act:close", label: "Open quarter-close cockpit", icon: Workflow, keywords: "sign off nav commentary", run: go("/gp/operations?tab=close") });
      a.push({ id: "act:requests", label: "Answer LP requests", icon: MessageSquarePlus, keywords: "inbox reply", run: go("/gp/operations?tab=requests") });
      a.push({ id: "act:watch", label: "Covenant watchlist", icon: Landmark, keywords: "breach headroom credit", run: go("/gp/credit?tab=watchlist") });
    } else {
      a.push({ id: "act:ack", label: "Acknowledge notices", icon: HandCoins, keywords: "capital call distribution due", run: go("/lp/cash#notices") });
      a.push({ id: "act:req", label: "New request to investor relations", icon: MessageSquarePlus, keywords: "question ask ir support", run: go("/lp/requests?new=1") });
    }
    a.push({ id: "act:theme", label: "Toggle light / dark theme", icon: Moon, keywords: "appearance dark mode", run: () => { close(); toggleTheme(); } });
    a.push({ id: "act:help", label: "Keyboard shortcuts", icon: Keyboard, keywords: "help keys", run: () => { close(); setHelpOpen(true); } });
    for (const p of [...(session?.personas?.lp ?? []), ...(session?.personas?.gp ?? [])]) {
      if (p.email === persona) continue;
      a.push({ id: `persona:${p.email}`, label: `Switch persona: ${p.name}`, icon: UserRound, keywords: "demo persona login as", run: () => { close(); setPersona(p.email); } });
    }
    return a;
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [side, session, persona]);

  const entityRoute = (h: SearchHit): (() => void) => {
    if (side === "gp") {
      if (h.node_type === "Fund") return go(`/gp/funds/${h.node_key}`);
      if (h.node_type === "Investor") return go(`/gp/investors/${h.node_key}`);
      if (h.node_type === "Loan") return go(`/gp/credit/loans/${h.node_key}`);
      return go(`/gp/graph/${encodeURIComponent(h.node_id)}`);
    }
    if (h.node_type === "Fund") return go(`/lp/funds/${h.node_key}`);
    if (h.node_type === "Investor")
      return () => {
        close();
        setInvestor(h.node_key);
      };
    return go(`/lp/graph/${encodeURIComponent(h.node_id)}`);
  };

  const hits = dq.length >= 2 && q.trim().length >= 2 ? search.data ?? [] : [];
  const fundHits = side === "gp" && /call|distribut/i.test(q) ? hits.filter((h) => h.node_type === "Fund").slice(0, 3) : [];

  const shownPages = pages.filter((p) => match(p, q));
  const shownActions = actions.filter((p) => match(p, q)).slice(0, q ? 8 : 6);
  const looksLikeQuestion = /\?$|^(what|which|how|why|who|show|list|am i|are we|is|does)\b/i.test(q.trim());
  const nothing = q.length > 0 && !shownPages.length && !shownActions.length && !hits.length;

  if (!paletteOpen) return null;

  const askItem = q.trim() ? (
    <Command.Item value="ask" onSelect={() => { close(); openAsk(q.trim()); }} data-testid="palette-ask">
      <Sparkles className="size-4 text-accent" />
      <span className="truncate">
        Ask: <span className="text-fg">“{q.trim()}”</span>
      </span>
      <ArrowRight className="ml-auto size-3.5 text-fg-3" />
    </Command.Item>
  ) : null;

  return createPortal(
    <div className="fixed inset-0 z-50 flex items-start justify-center p-4 pt-[12vh]" role="dialog" aria-modal="true" aria-label="Command palette">
      <div className="anim-fade fixed inset-0 bg-[var(--overlay)]" onClick={close} />
      <Command
        shouldFilter={false}
        loop
        className="anim-pop relative w-full max-w-[640px] overflow-hidden rounded-2xl border border-line bg-surface shadow-modal"
        onKeyDown={(e) => {
          if (e.key === "Escape") close();
        }}
      >
        <div className="flex items-center gap-2.5 border-b border-line px-4">
          <Search className="size-4 text-fg-3" />
          <Command.Input
            autoFocus
            value={q}
            onValueChange={setQ}
            placeholder={side === "gp" ? "Search funds, borrowers, LPs, actions… or ask a question" : "Search funds, companies, pages… or ask a question"}
            className="h-12 flex-1 bg-transparent text-[14.5px] text-fg placeholder:text-fg-3 focus:outline-none"
            data-testid="palette-input"
          />
          {search.isFetching && <Spinner className="size-3.5" />}
          <Kbd>Esc</Kbd>
        </div>
        <Command.List className="max-h-[420px] overflow-y-auto p-1.5">
          {(looksLikeQuestion || nothing) && askItem && <Command.Group heading="Ask">{askItem}</Command.Group>}
          {fundHits.length > 0 && (
            <Command.Group heading="Actions">
              {fundHits.map((h) => (
                <Command.Item key={`call-${h.node_key}`} value={`call-${h.node_key}`} onSelect={go(`/gp/operations?tab=notices&new=${/distribut/i.test(q) ? "DISTRIBUTION" : "CAPITAL_CALL"}&fund=${h.node_key}`)}>
                  <HandCoins className="size-4" />
                  New {/distribut/i.test(q) ? "distribution" : "capital call"} for {h.label}
                </Command.Item>
              ))}
            </Command.Group>
          )}
          {hits.length > 0 && (
            <Command.Group heading="Knowledge graph">
              {hits.slice(0, 10).map((h) => {
                const Icon = TYPE_ICON[h.node_type] ?? Search;
                return (
                  <Command.Item key={h.node_id} value={h.node_id} onSelect={entityRoute(h)} data-testid="palette-entity">
                    <Icon className="size-4" />
                    <span className="truncate">{h.label}</span>
                    <span className="ml-auto text-[11.5px] text-fg-3">
                      {h.node_type} · {h.node_key}
                    </span>
                  </Command.Item>
                );
              })}
            </Command.Group>
          )}
          {shownPages.length > 0 && (
            <Command.Group heading="Pages">
              {shownPages.map((p) => (
                <Command.Item key={p.id} value={p.id} onSelect={p.run}>
                  <p.icon className="size-4" />
                  {p.label}
                  {p.hint && <span className="ml-auto text-[11px] text-fg-3">{p.hint}</span>}
                </Command.Item>
              ))}
            </Command.Group>
          )}
          {shownActions.length > 0 && (
            <Command.Group heading="Actions">
              {shownActions.map((p) => (
                <Command.Item key={p.id} value={p.id} onSelect={p.run}>
                  <p.icon className="size-4" />
                  {p.label}
                </Command.Item>
              ))}
            </Command.Group>
          )}
          {!looksLikeQuestion && !nothing && askItem && <Command.Group heading="Ask">{askItem}</Command.Group>}
        </Command.List>
        <div className="flex items-center gap-3 border-t border-line bg-subtle px-4 py-2 text-[11.5px] text-fg-3">
          <span className="inline-flex items-center gap-1">
            <Kbd>↑</Kbd>
            <Kbd>↓</Kbd> navigate
          </span>
          <span className="inline-flex items-center gap-1">
            <Kbd>↵</Kbd> open
          </span>
          <span className="ml-auto">Falls through to Ask when nothing matches</span>
        </div>
      </Command>
    </div>,
    document.body,
  );
}
