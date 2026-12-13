import { createContext, useCallback, useContext, useMemo, useState, type ReactNode } from "react";
import { CheckCircle2, ChevronRight, Download, FlaskConical, GitCommitHorizontal, Sigma, Table2, XCircle } from "lucide-react";
import { formatByKey, humanize } from "@/lib/format";
import { tableOf, useExplain, type ExplainInput, type ExplainRef, type ExplainResult, type ExplainSource, type ExplainStep } from "@/lib/explain";
import { metricLabel, TrustMarker, useDefinition } from "./Explain";
import { Drawer } from "./overlay";
import { Button, Chip, cx, ErrorState, Skeleton } from "./ui";

/* ------------------------------------------------------------------ context: one drawer for the whole app */
const Ctx = createContext<{ openExplain: (r: ExplainRef) => void }>({ openExplain: () => {} });
export const useExplainDrawer = () => useContext(Ctx);

export function ExplainProvider({ children }: { children: ReactNode }) {
  const [ref, setRef] = useState<ExplainRef | null>(null);
  const openExplain = useCallback((r: ExplainRef) => setRef(r), []);
  const close = useCallback(() => setRef(null), []);
  const value = useMemo(() => ({ openExplain }), [openExplain]);
  return (
    <Ctx.Provider value={value}>
      {children}
      <ExplainDrawer ref_={ref} onClose={close} />
    </Ctx.Provider>
  );
}

/* ------------------------------------------------------------------ formatting helpers */
function fmtVal(v: unknown, unit?: string | null, hint?: string): string {
  if (v === null || v === undefined || v === "") return "—";
  if (typeof v !== "number") return String(v);
  switch (unit) {
    case "multiple":
      return `${v.toFixed(2)}x`;
    case "rate":
    case "ratio":
      return `${(v * 100).toFixed(2)}%`;
    case "basis_points":
      return `${Math.round(v)} bps`;
    case "currency_amount":
      return v.toLocaleString("en-US", { maximumFractionDigits: 0 });
    case "count":
      return v.toLocaleString("en-US");
    default:
      return hint ? formatByKey(hint, v) : Math.abs(v) >= 1000 ? v.toLocaleString("en-US", { maximumFractionDigits: 2 }) : String(Number(v.toPrecision(6)));
  }
}

const srcText = (s?: ExplainSource | string | null) =>
  !s ? null : typeof s === "string" ? s : [s.feed && `feed ${s.feed}`, s.file, s.table].filter(Boolean).join(" · ") || null;

function csv(columns: string[], rows: unknown[][]): string {
  const esc = (v: unknown) => {
    const t = v === null || v === undefined ? "" : String(v);
    return /[",\n]/.test(t) ? `"${t.replace(/"/g, '""')}"` : t;
  };
  return [columns.map(esc).join(","), ...rows.map((r) => r.map(esc).join(","))].join("\n");
}

function download(name: string, text: string) {
  const url = URL.createObjectURL(new Blob([text], { type: "text/csv" }));
  const a = document.createElement("a");
  a.href = url;
  a.download = name;
  a.click();
  URL.revokeObjectURL(url);
}

function Section({ title, icon: Icon, children, testId, defaultOpen = true }: { title: string; icon: typeof Sigma; children: ReactNode; testId: string; defaultOpen?: boolean }) {
  return (
    <details open={defaultOpen} className="group rounded-xl border border-line" data-testid={testId}>
      <summary className="flex cursor-pointer list-none items-center gap-2 px-3.5 py-2.5 text-[12.5px] font-semibold text-fg outline-none select-none focus-visible:ring-2 focus-visible:ring-accent/30 rounded-xl">
        <ChevronRight className="size-3.5 text-fg-3 transition-transform group-open:rotate-90" />
        <Icon className="size-3.5 text-fg-3" />
        {title}
      </summary>
      <div className="border-t border-line px-3.5 py-3 text-[12.5px] leading-relaxed text-fg-2">{children}</div>
    </details>
  );
}

function Inputs({ inputs }: { inputs: ExplainInput[] }) {
  return (
    <dl className="divide-y divide-line">
      {inputs.map((i) => (
        <div key={i.label} className="flex items-baseline gap-3 py-1.5">
          <dt className="min-w-0 flex-1">
            <div className="text-fg">{i.label}</div>
            {srcText(i.source) && <div className="truncate text-[11px] text-fg-3">{srcText(i.source)}</div>}
          </dt>
          <dd className="font-medium text-fg tnum">{fmtVal(i.value, i.unit, i.label)}</dd>
        </div>
      ))}
    </dl>
  );
}

function Steps({ steps, testId }: { steps: ExplainStep[]; testId?: string }) {
  return (
    <ol className="space-y-2" data-testid={testId}>
      {steps.map((s, i) => (
        <li key={i} className="grid grid-cols-[1.25rem_1fr] gap-2">
          <span className="mt-0.5 flex size-5 items-center justify-center rounded-full bg-subtle text-[10.5px] font-semibold text-fg-2">{i + 1}</span>
          <div className="min-w-0">
            <div className="text-fg">{s.label}</div>
            <div className="mt-0.5 rounded-md bg-subtle px-2 py-1 font-mono text-[11.5px] break-words text-fg">
              {s.expression_with_numbers}
              {s.result !== null && s.result !== undefined && <span className="text-fg-2"> = <strong className="text-fg">{typeof s.result === "number" ? Number(s.result.toPrecision(8)).toLocaleString("en-US", { maximumFractionDigits: 6 }) : s.result}</strong></span>}
            </div>
          </div>
        </li>
      ))}
    </ol>
  );
}

function InputRows({ name, rows }: { name: string; rows: NonNullable<ExplainResult["input_rows"]>[string] }) {
  const [open, setOpen] = useState(false);
  const t = tableOf(rows);
  return (
    <div className="mt-3 rounded-lg border border-line" data-testid="explain-input-rows">
      <div className="flex items-center gap-2 px-3 py-2">
        <button className="inline-flex items-center gap-1.5 font-medium text-fg hover:text-accent" onClick={() => setOpen((o) => !o)} aria-expanded={open}>
          <ChevronRight className={cx("size-3.5 transition-transform", open && "rotate-90")} />
          {humanize(name)} <span className="font-normal text-fg-3">· {t.rows.length} rows{rows.truncated ? " (truncated)" : ""}</span>
        </button>
        <span className="ml-auto truncate text-[11px] text-fg-3">{srcText(rows.source)}</span>
        <Button size="sm" variant="ghost" icon={Download} onClick={() => download(`${name}.csv`, csv(t.columns, t.rows))}>
          CSV
        </Button>
      </div>
      {open && (
        <div className="max-h-72 overflow-auto border-t border-line">
          <table className="w-full text-[11.5px]">
            <thead className="sticky top-0 bg-subtle text-fg-3">
              <tr>
                {t.columns.map((c) => (
                  <th key={c} className="px-2 py-1.5 text-left font-medium whitespace-nowrap">
                    {humanize(c)}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {t.rows.map((r, i) => (
                <tr key={i} className="border-t border-line">
                  {r.map((v, j) => (
                    <td key={j} className={cx("px-2 py-1 whitespace-nowrap", typeof v === "number" && "text-right tnum")}>
                      {typeof v === "number" ? v.toLocaleString("en-US", { maximumFractionDigits: 2 }) : String(v ?? "—")}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}

/** Answer first; data, calculation, check, example and lineage progressively disclosed. */
export function ExplainBodyFull({ d, ref_ }: { d: ExplainResult; ref_: ExplainRef }) {
  const def = useDefinition(ref_.metric);
  const unit = d.unit ?? def.data?.unit;
  const exampleInputs = d.example?.inputs ? (Array.isArray(d.example.inputs) ? d.example.inputs : Object.entries(d.example.inputs).map(([label, value]) => ({ label, value: value as number }))) : [];
  const notes = Array.isArray(d.notes) ? d.notes : d.notes ? [d.notes] : [];
  return (
    <div className="space-y-3" data-testid="explain-content">
      <div className="rounded-xl bg-subtle px-4 py-3" data-testid="explain-answer">
        <div className="text-[11px] font-medium tracking-wider text-fg-3 uppercase">Answer</div>
        <div className="mt-0.5 text-[26px] font-semibold tracking-tight text-fg tnum" data-testid="explain-value">
          {fmtVal(d.value, unit, d.metric)}
        </div>
        <p className="mt-1 text-[12.5px] text-fg-2">{d.definition ?? def.data?.definition}</p>
        <div className="mt-2 flex flex-wrap items-center gap-2 text-[11.5px]">
          {d.matches === true && (
            <Chip tone="good" icon={CheckCircle2}>
              <span data-testid="explain-match">Recomputed · matches</span>
            </Chip>
          )}
          {d.matches === false && (
            <Chip tone="bad" icon={XCircle}>
              <span data-testid="explain-match">Recomputed · differs</span>
            </Chip>
          )}
          {d.standard && <span className="text-fg-3">{d.standard}</span>}
          {def.data && <TrustMarker count={def.data.verification_count} tests={def.data.verified_by} />}
        </div>
      </div>

      <Section title="Your data" icon={Table2} testId="explain-data">
        {d.inputs?.length ? <Inputs inputs={d.inputs} /> : <p className="text-fg-3">No inputs reported.</p>}
        {Object.entries(d.input_rows ?? {}).map(([name, rows]) => (
          <InputRows key={name} name={name} rows={rows} />
        ))}
      </Section>

      <Section title="Calculation" icon={Sigma} testId="explain-calculation">
        {d.formula && <code className="mb-3 block rounded-md border border-line px-2 py-1.5 font-mono text-[11.5px] break-words text-fg">{d.formula}</code>}
        <Steps steps={d.steps ?? []} testId="explain-steps" />
      </Section>

      <Section title="Check" icon={CheckCircle2} testId="explain-check">
        <div className="grid grid-cols-2 gap-3">
          <div>
            <div className="text-[11px] text-fg-3">Reported (gold table)</div>
            <div className="font-medium text-fg tnum">{fmtVal(d.value, unit, d.metric)}</div>
          </div>
          <div>
            <div className="text-[11px] text-fg-3">Recomputed from inputs</div>
            <div className="font-medium text-fg tnum">{fmtVal(d.recomputed, unit, d.metric)}</div>
          </div>
        </div>
        <p className={cx("mt-2 inline-flex items-center gap-1", d.matches ? "text-good-fg" : d.matches === false ? "text-bad-fg" : "text-fg-3")}>
          {d.matches ? <CheckCircle2 className="size-3.5" /> : d.matches === false ? <XCircle className="size-3.5" /> : null}
          {d.matches ? "Matches the reported figure" : d.matches === false ? "Does not match — flagged for data quality review" : "Not recomputed"}
        </p>
      </Section>

      {d.example && (
        <Section title="Worked example" icon={FlaskConical} testId="explain-example" defaultOpen={false}>
          {exampleInputs.length > 0 && <Inputs inputs={exampleInputs} />}
          {d.example.steps && <div className="mt-2"><Steps steps={d.example.steps} /></div>}
          {d.example.result !== undefined && (
            <p className="mt-2 text-fg">
              Result: <strong className="tnum">{fmtVal(d.example.result, unit, d.metric)}</strong>
            </p>
          )}
        </Section>
      )}

      {!!d.lineage?.length && (
        <Section title="Lineage" icon={GitCommitHorizontal} testId="explain-lineage" defaultOpen={false}>
          <ol className="flex flex-wrap items-center gap-1.5" aria-label="Lineage from source to gold">
            {d.lineage.map((l, i) => {
              const text = typeof l === "string" ? l : [l.layer && humanize(l.layer), l.feed ?? l.file ?? l.table ?? l.name].filter(Boolean).join(": ");
              return (
                <li key={i} className="inline-flex items-center gap-1.5">
                  {i > 0 && <ChevronRight className="size-3 text-fg-3" aria-hidden />}
                  <code className="rounded-md bg-subtle px-1.5 py-0.5 text-[11px] text-fg">{text}</code>
                </li>
              );
            })}
          </ol>
        </Section>
      )}
      {notes.length > 0 && (
        <ul className="list-disc space-y-0.5 pl-5 text-[11.5px] text-fg-3">
          {notes.map((n) => (
            <li key={n}>{n}</li>
          ))}
        </ul>
      )}
    </div>
  );
}

function ExplainDrawer({ ref_, onClose }: { ref_: ExplainRef | null; onClose: () => void }) {
  const q = useExplain(ref_);
  return (
    <Drawer
      open={!!ref_}
      onClose={onClose}
      z={60}
      width={560}
      testId="explain-drawer"
      title={ref_ ? `Explain · ${ref_.label ?? metricLabel(ref_.metric)}` : ""}
      sub={ref_ ? <span className="font-mono text-[11px]">{ref_.table} · {Object.entries(ref_.key).map(([k, v]) => `${k}=${v}`).join(", ")}</span> : undefined}
    >
      {!ref_ ? null : q.isLoading ? (
        <div className="space-y-3">
          <Skeleton className="h-24" />
          <Skeleton className="h-40" />
        </div>
      ) : q.error ? (
        <ErrorState error={q.error} onRetry={() => q.refetch()} />
      ) : q.data ? (
        <ExplainBodyFull d={q.data} ref_={ref_} />
      ) : null}
    </Drawer>
  );
}
