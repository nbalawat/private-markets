import { useEffect, useRef, useState, type ReactNode } from "react";
import { useMutation } from "@tanstack/react-query";
import { ArrowUp, BookOpen, ChevronRight, Code2, Network, RotateCcw, Sparkles, Wrench, X } from "lucide-react";
import { useSession } from "@/app/session";
import { useUi } from "@/app/ui-state";
import { BarList } from "@/components/charts";
import { cx, IconButton, Spinner } from "@/components/ui";
import { apiPost, errorMessage } from "@/lib/api";
import { formatByKey, humanize } from "@/lib/format";
import type { AskResult } from "@/lib/types";

const SUGGEST = {
  lp: ["What is my look-through exposure by sector?", "Which borrowers am I exposed to through my credit funds?", "Which of my funds trail public markets?", "What does DPI mean?"],
  gp: ["Which sponsors are we most exposed to?", "Which LPs are most exposed to Technology?", "What is the TVPI of each buyout fund?", "Which obligors are financed by more than one fund?", "What does ytw mean?"],
};

interface Turn {
  id: number;
  q: string;
  res?: AskResult;
  error?: string;
}

/** Minimal, safe markdown: **bold**, `code`, paragraphs. */
export function Md({ text }: { text: string }) {
  const paras = text.split(/\n{2,}/);
  const inline = (s: string): ReactNode[] =>
    s.split(/(\*\*[^*]+\*\*|`[^`]+`)/g).map((part, i) => {
      if (part.startsWith("**") && part.endsWith("**")) return <strong key={i}>{part.slice(2, -2)}</strong>;
      if (part.startsWith("`") && part.endsWith("`")) return <code key={i}>{part.slice(1, -1)}</code>;
      return <span key={i}>{part}</span>;
    });
  return (
    <div className="md text-[13.5px] leading-relaxed text-fg">
      {paras.map((p, i) => (
        <p key={i}>{inline(p)}</p>
      ))}
    </div>
  );
}

export function AskAnswer({ res }: { res: AskResult }) {
  const [showAll, setShowAll] = useState(false);
  const rows = res.table?.rows ?? [];
  const cols = (res.table?.columns ?? []).filter((c) => !/^(investor_id)$/.test(c));
  const chart = res.chart && rows.length && res.chart.y in rows[0] ? res.chart : null;
  return (
    <div className="space-y-3" data-testid="ask-answer">
      {res.answer && <Md text={res.answer} />}
      {res.path.length > 0 && (
        <div data-testid="ask-path">
          <div className="mb-1 flex items-center gap-1 text-[11px] font-medium uppercase tracking-wider text-fg-3">
            <Network className="size-3" /> Path through the knowledge graph
          </div>
          <div className="flex flex-wrap items-center gap-1">
            {res.path.map((p, i) => (
              <span key={i} className="inline-flex items-center gap-1">
                {i > 0 && <ChevronRight className="size-3 text-fg-3" />}
                <span className="rounded-md border border-line bg-subtle px-1.5 py-0.5 text-[11.5px] text-fg-2">{p}</span>
              </span>
            ))}
          </div>
        </div>
      )}
      {chart && (
        <div className="rounded-lg border border-line p-2.5">
          <div className="mb-1.5 text-[11.5px] text-fg-3">
            {humanize(chart.y)} by {humanize(chart.x).toLowerCase()} (top {Math.min(10, rows.length)})
          </div>
          <BarList
            items={rows.slice(0, 10).map((r, i) => ({ key: String(i), label: String(r[chart.x] ?? "—"), value: Number(r[chart.y]) || 0 }))}
            format={(v) => formatByKey(chart.y, v)}
          />
        </div>
      )}
      {rows.length > 0 && (
        <div>
          <div className="overflow-auto rounded-lg border border-line">
            <table className="w-full text-[12px]">
              <thead className="bg-subtle">
                <tr>
                  {cols.map((c) => (
                    <th key={c} className="px-2 py-1.5 text-left font-medium whitespace-nowrap text-fg-3">
                      {humanize(c)}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {(showAll ? rows : rows.slice(0, 6)).map((r, i) => (
                  <tr key={i} className="border-t border-line">
                    {cols.map((c) => (
                      <td key={c} className={cx("px-2 py-1 whitespace-nowrap", typeof r[c] === "number" && "text-right tnum")}>
                        {formatByKey(c, r[c])}
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {rows.length > 6 && (
            <button className="mt-1 text-[12px] font-medium text-accent hover:underline" onClick={() => setShowAll((s) => !s)}>
              {showAll ? "Show fewer rows" : `Show all ${rows.length} rows`}
            </button>
          )}
        </div>
      )}
      {res.definitions.length > 0 && (
        <div className="rounded-lg bg-subtle p-2.5">
          <div className="mb-1 flex items-center gap-1 text-[11px] font-medium uppercase tracking-wider text-fg-3">
            <BookOpen className="size-3" /> Definitions used
          </div>
          {res.definitions.map((d) => (
            <div key={d.term} className="text-[12.5px] text-fg-2">
              <span className="font-semibold text-fg">{d.term}</span> — {d.definition}
              {d.formula && <code className="mt-1 block font-mono text-[11.5px] text-fg">{d.formula}</code>}
            </div>
          ))}
        </div>
      )}
      {res.tools.length > 0 && (
        <details className="group rounded-lg border border-line" data-testid="ask-how">
          <summary className="flex cursor-pointer list-none items-center gap-1.5 px-2.5 py-2 text-[12px] font-medium text-fg-2 hover:text-fg">
            <Wrench className="size-3.5" /> How I got this
            <ChevronRight className="ml-auto size-3.5 transition-transform group-open:rotate-90" />
          </summary>
          <div className="space-y-2 border-t border-line px-2.5 py-2">
            {res.tools.map((t, i) => (
              <div key={i}>
                <div className="flex items-center gap-1.5 text-[12px] text-fg">
                  <Code2 className="size-3.5 text-fg-3" /> Governed tool <code className="rounded bg-subtle px-1 font-mono text-[11.5px]">{t.name}</code>
                </div>
                {t.sql && <pre className="mt-1 max-h-56 overflow-auto rounded-md bg-subtle p-2 font-mono text-[11px] leading-snug whitespace-pre-wrap text-fg-2">{t.sql.trim()}</pre>}
              </div>
            ))}
          </div>
        </details>
      )}
      {res.suggestions && res.suggestions.length > 0 && <div className="text-[12px] text-fg-3">Try one of the suggestions below.</div>}
    </div>
  );
}

export function AskPanel() {
  const { askOpen, closeAsk, askSeed } = useUi();
  const { side, persona, investor } = useSession();
  const [turns, setTurns] = useState<Turn[]>([]);
  const [q, setQ] = useState("");
  const conv = useRef<string | undefined>(undefined);
  const inputRef = useRef<HTMLTextAreaElement>(null);
  const endRef = useRef<HTMLDivElement>(null);

  const ask = useMutation({
    mutationFn: (question: string) => apiPost<AskResult>(`/api/${side}/ask`, { question, conversation_id: conv.current }),
  });

  const submit = (question: string) => {
    const text = question.trim();
    if (!text) return;
    const id = Date.now();
    setTurns((t) => [...t, { id, q: text }]);
    setQ("");
    ask.mutate(text, {
      onSuccess: (res) => {
        conv.current = res.conversation_id ?? conv.current;
        setTurns((t) => t.map((x) => (x.id === id ? { ...x, res } : x)));
      },
      onError: (e) => setTurns((t) => t.map((x) => (x.id === id ? { ...x, error: errorMessage(e) } : x))),
    });
  };

  // new conversation when the identity changes
  useEffect(() => {
    setTurns([]);
    conv.current = undefined;
  }, [persona, investor, side]);

  useEffect(() => {
    if (askSeed) submit(askSeed.q);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [askSeed]);

  useEffect(() => {
    if (askOpen) setTimeout(() => inputRef.current?.focus(), 50);
  }, [askOpen]);

  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [turns]);

  if (!askOpen) return null;
  return (
    <aside className="anim-slide fixed inset-y-0 right-0 z-30 flex w-[460px] max-w-full flex-col border-l border-line bg-surface shadow-modal" aria-label="Ask" data-testid="ask-panel">
      <header className="flex items-center gap-2 border-b border-line px-4 py-3">
        <span className="flex size-7 items-center justify-center rounded-lg bg-accent-soft text-accent">
          <Sparkles className="size-4" />
        </span>
        <div className="min-w-0 flex-1">
          <div className="text-[14px] font-semibold">Ask</div>
          <div className="text-[11.5px] text-fg-3">Governed answers: knowledge-graph tools, metrics, glossary{side === "lp" ? " — scoped to your entitlements" : ""}</div>
        </div>
        {turns.length > 0 && <IconButton icon={RotateCcw} label="New conversation" onClick={() => { setTurns([]); conv.current = undefined; }} />}
        <IconButton icon={X} label="Close Ask" onClick={closeAsk} />
      </header>
      <div className="min-h-0 flex-1 space-y-5 overflow-y-auto px-4 py-4">
        {turns.length === 0 && (
          <div>
            <p className="mb-3 text-[13px] text-fg-2">Ask in plain English. Every answer shows the number, the path it followed, the definitions and the SQL — never free text alone.</p>
            <div className="space-y-1.5">
              {SUGGEST[side].map((s) => (
                <button key={s} onClick={() => submit(s)} className="flex w-full items-center gap-2 rounded-lg border border-line px-3 py-2 text-left text-[12.5px] text-fg-2 hover:border-line-strong hover:bg-hover hover:text-fg">
                  <Sparkles className="size-3.5 shrink-0 text-accent" /> {s}
                </button>
              ))}
            </div>
          </div>
        )}
        {turns.map((t) => (
          <div key={t.id} className="space-y-2.5">
            <div className="ml-10 rounded-xl rounded-br-sm bg-accent px-3 py-2 text-[13px] text-accent-fg">{t.q}</div>
            {t.res ? (
              <>
                <AskAnswer res={t.res} />
                {t.res.suggestions && (
                  <div className="flex flex-wrap gap-1.5">
                    {t.res.suggestions.map((s) => (
                      <button key={s} onClick={() => submit(s)} className="rounded-full border border-line px-2.5 py-1 text-[12px] text-fg-2 hover:bg-hover hover:text-fg">
                        {s}
                      </button>
                    ))}
                  </div>
                )}
              </>
            ) : t.error ? (
              <div className="rounded-lg bg-bad-soft px-3 py-2 text-[12.5px] text-bad-fg">{t.error}</div>
            ) : (
              <div className="flex items-center gap-2 text-[12.5px] text-fg-3">
                <Spinner className="size-3.5" /> Routing to a governed tool…
              </div>
            )}
          </div>
        ))}
        <div ref={endRef} />
      </div>
      <form
        className="border-t border-line p-3"
        onSubmit={(e) => {
          e.preventDefault();
          submit(q);
        }}
      >
        <div className="flex items-end gap-2 rounded-xl border border-line-strong bg-surface p-1.5 focus-within:border-accent focus-within:ring-2 focus-within:ring-accent/20">
          <textarea
            ref={inputRef}
            value={q}
            rows={1}
            onChange={(e) => setQ(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter" && !e.shiftKey) {
                e.preventDefault();
                submit(q);
              }
            }}
            placeholder="e.g. Which sponsors are we most exposed to?"
            className="max-h-32 min-h-8 flex-1 resize-none bg-transparent px-1.5 py-1.5 text-[13px] text-fg placeholder:text-fg-3 focus:outline-none"
            aria-label="Ask a question"
            data-testid="ask-input"
          />
          <button type="submit" disabled={!q.trim() || ask.isPending} className="flex size-8 items-center justify-center rounded-lg bg-accent text-accent-fg disabled:opacity-40" aria-label="Send">
            <ArrowUp className="size-4" />
          </button>
        </div>
      </form>
    </aside>
  );
}
