import { useEffect, useRef, useState } from "react";
import { NavLink, Outlet, useLocation, useNavigate } from "react-router-dom";
import { Check, ChevronsUpDown, CircleHelp, Database, Moon, PanelLeftClose, PanelLeftOpen, Search, ShieldCheck, Sparkles, Sun } from "lucide-react";
import { navFor } from "@/app/nav";
import { useApi, useSession } from "@/app/session";
import { useUi } from "@/app/ui-state";
import { Dialog, Floating } from "@/components/overlay";
import { Avatar, cx, IconButton, Kbd } from "@/components/ui";
import { date } from "@/lib/format";
import type { SearchHit } from "@/lib/types";
import { AskPanel } from "./AskPanel";
import { CommandPalette } from "./CommandPalette";
import { SNAPSHOT } from "@/lib/snapshot";
import { InboxButton } from "./Inbox";

function useMedia(q: string) {
  const [m, setM] = useState(() => window.matchMedia(q).matches);
  useEffect(() => {
    const mq = window.matchMedia(q);
    const h = () => setM(mq.matches);
    mq.addEventListener("change", h);
    return () => mq.removeEventListener("change", h);
  }, [q]);
  return m;
}

function isTyping(e: KeyboardEvent) {
  const t = e.target as HTMLElement | null;
  return !!t && (t.tagName === "INPUT" || t.tagName === "TEXTAREA" || t.tagName === "SELECT" || t.isContentEditable);
}

function useShortcuts() {
  const { setPaletteOpen, paletteOpen, setHelpOpen, openAsk, askOpen, closeAsk, toggleNav } = useUi();
  const { side } = useSession();
  const navigate = useNavigate();
  const pending = useRef<number | null>(null);

  useEffect(() => {
    const h = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setPaletteOpen(!paletteOpen);
        return;
      }
      if ((e.metaKey || e.ctrlKey) && e.key === "j") {
        e.preventDefault();
        if (askOpen) closeAsk();
        else openAsk();
        return;
      }
      if ((e.metaKey || e.ctrlKey) && e.key === "\\") {
        e.preventDefault();
        toggleNav();
        return;
      }
      if (isTyping(e) || e.metaKey || e.ctrlKey || e.altKey || paletteOpen) return;
      if (document.querySelector("[role=dialog]")) return;
      if (e.key === "?") {
        e.preventDefault();
        setHelpOpen(true);
        return;
      }
      if (pending.current) {
        window.clearTimeout(pending.current);
        pending.current = null;
        const item = navFor(side).find((n) => n.key === e.key.toLowerCase());
        if (item) {
          e.preventDefault();
          navigate(item.to);
        }
        return;
      }
      if (e.key === "g") {
        pending.current = window.setTimeout(() => (pending.current = null), 900);
      }
    };
    window.addEventListener("keydown", h);
    return () => window.removeEventListener("keydown", h);
  }, [side, navigate, paletteOpen, setPaletteOpen, setHelpOpen, openAsk, askOpen, closeAsk, toggleNav]);
}

function PersonaSwitcher({ collapsed }: { collapsed: boolean }) {
  const { session, persona, setPersona } = useSession();
  const anchor = useRef<HTMLButtonElement>(null);
  const [open, setOpen] = useState(false);
  const me = session?.user;
  const personas = session?.personas;
  return (
    <>
      <button
        ref={anchor}
        disabled={!personas}
        onClick={() => setOpen((o) => !o)}
        className={cx("flex w-full items-center gap-2.5 rounded-lg p-1.5 text-left hover:bg-hover disabled:cursor-default disabled:hover:bg-transparent", collapsed && "justify-center")}
        data-testid="persona-switcher"
        aria-label="Switch persona"
      >
        <Avatar name={me?.name ?? persona} className="size-7 text-[11px]" />
        {!collapsed && (
          <>
            <span className="min-w-0 flex-1">
              <span className="block truncate text-[12.5px] font-medium text-fg">{me?.name.replace(/\s*\(.*\)$/, "") ?? persona}</span>
              <span className="block truncate text-[11px] text-fg-3">{personas ? "Demo persona · switch" : me?.email}</span>
            </span>
            {personas && <ChevronsUpDown className="size-3.5 text-fg-3" />}
          </>
        )}
      </button>
      {personas && (
        <Floating anchor={anchor} open={open} onClose={() => setOpen(false)} className="w-[300px] p-1.5">
          {(["lp", "gp"] as const).map((s) => (
            <div key={s} className="mb-1">
              <div className="px-2.5 pt-2 pb-1 text-[11px] font-medium uppercase tracking-wider text-fg-3">{s === "lp" ? "LP portal" : "GP workbench"}</div>
              {personas[s].map((p) => (
                <button
                  key={p.email}
                  onClick={() => {
                    setOpen(false);
                    setPersona(p.email);
                  }}
                  className="flex w-full items-center gap-2.5 rounded-lg px-2.5 py-1.5 text-left hover:bg-hover"
                  data-persona={p.email}
                >
                  <Avatar name={p.name} />
                  <span className="min-w-0 flex-1">
                    <span className="block truncate text-[12.5px] text-fg">{p.name}</span>
                    <span className="block truncate text-[11px] text-fg-3">{p.email}</span>
                  </span>
                  {p.email === persona && <Check className="size-3.5 text-accent" />}
                </button>
              ))}
            </div>
          ))}
          <div className="border-t border-line px-2.5 py-2 text-[11px] text-fg-3">Local mode only. On Databricks Apps the signed-in user is forwarded (on-behalf-of-user auth).</div>
        </Floating>
      )}
    </>
  );
}

function InvestorSwitcher() {
  const { investor, setInvestor } = useSession();
  const brief = useApi<{ investor_id: string; investor_name: string }>("/api/lp/briefing");
  const anchor = useRef<HTMLButtonElement>(null);
  const [open, setOpen] = useState(false);
  const [q, setQ] = useState("");
  const base = useApi<SearchHit[]>("/api/search?q=lp0", { staleTime: 5 * 60_000 });
  const typed = useApi<SearchHit[]>(q.trim().length >= 2 ? `/api/search?q=${encodeURIComponent(q.trim())}` : null, { staleTime: 5 * 60_000 });
  const baseInvestors = (base.data ?? []).filter((h) => h.node_type === "Investor");
  const investors = (q.trim().length >= 2 ? typed.data ?? [] : baseInvestors).filter((h) => h.node_type === "Investor");
  const current = brief.data ? `${brief.data.investor_name}` : investor ?? "…";
  const multi = baseInvestors.length > 1;
  return (
    <>
      <button
        ref={anchor}
        onClick={() => multi && setOpen((o) => !o)}
        className={cx("hidden h-8 items-center gap-2 rounded-lg border border-line bg-surface px-2.5 text-[12.5px] md:inline-flex", multi ? "hover:bg-hover" : "cursor-default")}
        title="Row-level security: you only see the investors you are entitled to"
        data-testid="investor-switcher"
      >
        <ShieldCheck className="size-3.5 text-good-fg" />
        <span className="text-fg-3">Viewing</span>
        <span className="max-w-[200px] truncate font-medium text-fg max-lg:max-w-[140px]">{current}</span>
        {brief.data && <span className="text-fg-3">{brief.data.investor_id}</span>}
        {multi && <ChevronsUpDown className="size-3.5 text-fg-3" />}
      </button>
      <Floating anchor={anchor} open={open} onClose={() => setOpen(false)} className="w-[320px] p-1.5">
        <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Filter investors…" className="mb-1 h-8 w-full rounded-md bg-subtle px-2.5 text-[12.5px] focus:outline-none" autoFocus />
        <div className="max-h-72 overflow-y-auto">
          {investors.map((h) => (
              <button
                key={h.node_key}
                className="flex w-full items-center gap-2 rounded-md px-2.5 py-1.5 text-left text-[12.5px] hover:bg-hover"
                onClick={() => {
                  setOpen(false);
                  setInvestor(h.node_key);
                }}
              >
                <span className="flex-1 truncate">{h.label}</span>
                <span className="text-[11px] text-fg-3">{h.node_key}</span>
                {brief.data?.investor_id === h.node_key && <Check className="size-3.5 text-accent" />}
              </button>
            ))}
        </div>
      </Floating>
    </>
  );
}

function HelpDialog() {
  const { helpOpen, setHelpOpen } = useUi();
  const { side } = useSession();
  const rows: [string, string[]][] = [
    ["Command palette / search", ["⌘", "K"]],
    ["Ask (natural language)", ["⌘", "J"]],
    ["Toggle navigation", ["⌘", "\\"]],
    ["Show shortcuts", ["?"]],
    ["Filter the table", ["/"]],
    ["Move between rows / open", ["J", "K", "↵"]],
    ...navFor(side).map((n) => [`Go to ${n.label}`, ["G", n.key!.toUpperCase()]] as [string, string[]]),
  ];
  return (
    <Dialog open={helpOpen} onClose={() => setHelpOpen(false)} title="Keyboard shortcuts" sub="Built for experts — everything is one keystroke away." width={460}>
      <div className="divide-y divide-line">
        {rows.map(([l, keys]) => (
          <div key={l} className="flex items-center justify-between py-2 text-[13px]">
            <span className="text-fg-2">{l}</span>
            <span className="flex gap-1">
              {keys.map((k) => (
                <Kbd key={k}>{k}</Kbd>
              ))}
            </span>
          </div>
        ))}
      </div>
    </Dialog>
  );
}

export function Layout() {
  const { side, session, theme, toggleTheme } = useSession();
  const { navCollapsed, toggleNav, setPaletteOpen, openAsk, askOpen, setHelpOpen } = useUi();
  const location = useLocation();
  const mainRef = useRef<HTMLElement>(null);
  useShortcuts();

  useEffect(() => {
    if (!location.hash) mainRef.current?.scrollTo({ top: 0 });
    else setTimeout(() => document.getElementById(location.hash.slice(1))?.scrollIntoView({ behavior: "smooth", block: "start" }), 250);
  }, [location.pathname, location.hash]);

  const nav = navFor(side);
  const narrow = useMedia("(max-width: 1279.98px)");
  const collapsed = navCollapsed || narrow;

  return (
    <div className="flex h-full">
      <nav className={cx("flex shrink-0 flex-col border-r border-line bg-surface transition-[width] duration-200", collapsed ? "w-[60px]" : "w-[232px] max-xl:w-[60px]")} aria-label="Main">
        <div className={cx("flex h-14 items-center gap-2.5 px-4", collapsed && "justify-center px-0")}>
          <span className="flex size-7 shrink-0 items-center justify-center rounded-lg bg-gradient-to-br from-[#2b4acb] to-[#1e2f7a] text-white shadow-card">
            <svg viewBox="0 0 32 32" className="size-4" fill="currentColor" aria-hidden>
              <path d="M5 24 L13 8 L18 17 L21 12 L27 24 Z" />
            </svg>
          </span>
          {!collapsed && (
            <div className="min-w-0 max-xl:hidden">
              <div className="truncate text-[13.5px] font-semibold tracking-tight">Halcyon Crest</div>
              <div className="truncate text-[11px] text-fg-3">{side === "gp" ? "GP Workbench" : "LP Portal"}</div>
            </div>
          )}
        </div>
        <div className="flex-1 space-y-0.5 overflow-y-auto px-2.5 py-2">
          {nav.map((n) => (
            <NavLink
              key={n.to}
              to={n.to}
              title={collapsed ? n.label : undefined}
              className={({ isActive }) =>
                cx(
                  "group flex h-8 items-center gap-2.5 rounded-lg px-2.5 text-[13px] font-medium transition-colors",
                  isActive ? "bg-accent-soft text-accent" : "text-fg-2 hover:bg-hover hover:text-fg",
                  collapsed && "justify-center px-0",
                )
              }
            >
              <n.icon className="size-4 shrink-0" strokeWidth={1.9} />
              {!collapsed && <span className="flex-1 truncate max-xl:hidden">{n.label}</span>}
              {!collapsed && n.key && <span className="hidden text-[10.5px] text-fg-3 opacity-0 group-hover:opacity-100 xl:inline">G {n.key.toUpperCase()}</span>}
            </NavLink>
          ))}
        </div>
        <div className="space-y-1 border-t border-line p-2.5">
          <PersonaSwitcher collapsed={collapsed} />
          <button onClick={toggleNav} className={cx("flex h-8 w-full items-center gap-2.5 rounded-lg px-2.5 text-[12.5px] text-fg-3 hover:bg-hover hover:text-fg max-xl:hidden", collapsed && "justify-center px-0")} aria-label={collapsed ? "Expand navigation" : "Collapse navigation"}>
            {collapsed ? <PanelLeftOpen className="size-4" /> : <PanelLeftClose className="size-4" />}
            {!collapsed && "Collapse"}
          </button>
        </div>
      </nav>

      <div className="flex min-w-0 flex-1 flex-col">
        {SNAPSHOT && (
          <div role="note" data-testid="snapshot-banner" className="shrink-0 border-b border-line bg-subtle px-4 py-1.5 text-[12.5px] text-fg-2 md:px-6">
            <b className="font-semibold text-fg">Read-only snapshot.</b> Every screen and number below was captured from the running platform
            (fictional data as of 30 Sep 2026). Switch persona from the menu at the bottom left. Actions such as approvals are disabled.
          </div>
        )}
        <header className="flex h-14 shrink-0 items-center gap-2 border-b border-line bg-surface/80 px-4 backdrop-blur md:px-6">
          <button
            onClick={() => setPaletteOpen(true)}
            className="flex h-8 w-full max-w-[420px] items-center gap-2 rounded-lg border border-line bg-subtle px-2.5 text-left text-[13px] text-fg-3 transition-colors hover:border-line-strong hover:bg-hover"
            data-testid="search-button"
          >
            <Search className="size-3.5" />
            <span className="flex-1 truncate">Search or ask anything…</span>
            <span className="flex gap-0.5">
              <Kbd>⌘</Kbd>
              <Kbd>K</Kbd>
            </span>
          </button>
          <div className="ml-auto flex items-center gap-1.5">
            {side === "lp" && <InvestorSwitcher />}
            {session?.data_as_of && (
              <span className="hidden h-8 items-center gap-1.5 rounded-lg px-2 text-[12px] whitespace-nowrap text-fg-2 xl:inline-flex" title={`Latest quarter in the lakehouse. Backend: ${session.capabilities.backend}`} data-testid="freshness">
                <span className="relative flex size-2">
                  <span className="absolute inline-flex size-full animate-ping rounded-full bg-good opacity-40" />
                  <span className="relative inline-flex size-2 rounded-full bg-good" />
                </span>
                <Database className="size-3.5 text-fg-3" />
                Data as of <span className="font-medium text-fg tnum">{date(session.data_as_of)}</span>
              </span>
            )}
            <InboxButton />
            <IconButton icon={theme === "dark" ? Sun : Moon} label="Toggle theme" onClick={toggleTheme} />
            <IconButton icon={CircleHelp} label="Keyboard shortcuts (?)" onClick={() => setHelpOpen(true)} />
            <button
              onClick={() => openAsk()}
              className={cx("inline-flex h-8 items-center gap-1.5 rounded-lg bg-accent px-3 text-[13px] font-medium text-accent-fg shadow-card hover:bg-accent-hover", askOpen && "ring-2 ring-accent/30")}
              data-testid="ask-button"
            >
              <Sparkles className="size-3.5" /> Ask
            </button>
          </div>
        </header>
        <main ref={mainRef} className={cx("min-h-0 flex-1 overflow-y-auto", askOpen && "xl:mr-[460px]")} id="main">
          <div className="mx-auto w-full max-w-[1440px] px-4 py-6 md:px-6 lg:px-8">
            <Outlet />
          </div>
        </main>
      </div>
      <AskPanel />
      <CommandPalette />
      <HelpDialog />
    </div>
  );
}
