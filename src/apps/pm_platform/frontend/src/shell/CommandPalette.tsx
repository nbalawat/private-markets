import { useEffect, useMemo, useState } from "react";
import { createPortal } from "react-dom";
import { useNavigate } from "react-router-dom";
import { Command } from "cmdk";
import { ArrowRight, CircleDollarSign, HandCoins, Keyboard, Landmark, MessageSquarePlus, Moon, Search, Sparkles, UserRound, Workflow, type LucideIcon } from "lucide-react";
import { navFor } from "@/app/nav";
import { useSession } from "@/app/session";
import { useUi } from "@/app/ui-state";
import { Kbd, Spinner } from "@/components/ui";
import { Reasons, typeMeta, useOpenHit, useSemanticSearch } from "@/components/SemanticSearch";
import type { SemanticHit } from "@/lib/types";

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

/** ⌘K: semantic search (keywords + meaning + knowledge graph), pages and actions; questions fall through to Ask. */
export function CommandPalette() {
  const { paletteOpen, setPaletteOpen, openAsk, setHelpOpen } = useUi();
  const { side, persona, toggleTheme, session, setPersona } = useSession();
  const openHit = useOpenHit();
  const navigate = useNavigate();
  const [q, setQ] = useState("");
  const dq = useDebounced(q.trim(), 140);

  const search = useSemanticSearch(dq, { limit: 8, enabled: paletteOpen });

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

  const searchAll = go(`/${side}/search?q=${encodeURIComponent(q.trim())}`);
  const hitRun = (h: SemanticHit) => () => {
    close();
    if (h.route || (side === "lp" && h.doc_type === "Investor")) openHit(h);
    else navigate(`/${side}/search?q=${encodeURIComponent(q.trim())}`);
  };
  const fundKey = (h: SemanticHit) => h.doc_id.split(":")[1];

  const hits = dq.length >= 2 && q.trim().length >= 2 ? search.data?.results ?? [] : [];
  const fundHits = side === "gp" && /call|distribut/i.test(q) ? hits.filter((h) => h.doc_type === "Fund" && h.reasons.some((x) => x.kind === "name")).slice(0, 3) : [];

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
                <Command.Item key={`call-${fundKey(h)}`} value={`call-${fundKey(h)}`} onSelect={go(`/gp/operations?tab=notices&new=${/distribut/i.test(q) ? "DISTRIBUTION" : "CAPITAL_CALL"}&fund=${fundKey(h)}`)}>
                  <HandCoins className="size-4" />
                  New {/distribut/i.test(q) ? "distribution" : "capital call"} for {h.title}
                </Command.Item>
              ))}
            </Command.Group>
          )}
          {q.trim() && shownActions.length > 0 && (
            <Command.Group heading="Actions">
              {shownActions.map((p) => (
                <Command.Item key={p.id} value={p.id} onSelect={p.run}>
                  <p.icon className="size-4" />
                  {p.label}
                </Command.Item>
              ))}
            </Command.Group>
          )}
          {hits.length > 0 && (
            <Command.Group heading="Search">
              {hits.map((h) => {
                const m = typeMeta(h.doc_type);
                return (
                  <Command.Item key={h.doc_id} value={h.doc_id} onSelect={hitRun(h)} data-testid="palette-entity" className="!h-auto !items-start py-2">
                    <m.icon className="mt-0.5 size-4 shrink-0" />
                    <span className="min-w-0 flex-1">
                      <span className="flex items-center gap-2">
                        <span className="truncate">{h.title}</span>
                        <span className="ml-auto shrink-0 text-[11.5px] text-fg-3">{m.label}</span>
                      </span>
                      <span className="mt-1 block"><Reasons reasons={h.reasons} compact /></span>
                    </span>
                  </Command.Item>
                );
              })}
              <Command.Item value="search-all" onSelect={searchAll} data-testid="palette-search-all">
                <Search className="size-4" />
                See all results for “{q.trim()}”
                <span className="ml-auto text-[11.5px] text-fg-3">{search.data ? `${search.data.total} · ${search.data.modes.join(" · ")}` : ""}</span>
              </Command.Item>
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
          {!q.trim() && shownActions.length > 0 && (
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
