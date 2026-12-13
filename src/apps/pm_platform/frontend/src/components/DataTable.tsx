import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { useSearchParams } from "react-router-dom";
import { ArrowDown, ArrowUp, ChevronsUpDown, Download, Search } from "lucide-react";
import { formatByKey } from "@/lib/format";
import { Explain } from "./Explain";
import { useExplainAvailable, type ExplainRef } from "@/lib/explain";
import { useExplainDrawer } from "./ExplainDrawer";
import { cx, EmptyState, Input } from "./ui";

export interface Column<T> {
  key: string;
  label: ReactNode;
  /** glossary term for the header's definition popover (defaults to none) */
  term?: string;
  align?: "left" | "right" | "center";
  render?: (row: T) => ReactNode;
  value?: (row: T) => unknown;
  width?: number | string;
  className?: string;
  sortable?: boolean;
  hideBelow?: "md" | "lg" | "xl";
  /** export value */
  csv?: (row: T) => string | number | null;
  /** (metric, gold table, row grain) behind each cell, for "Explain this number" */
  explain?: (row: T) => ExplainRef | null;
}

interface Props<T> {
  rows: T[];
  columns: Column<T>[];
  rowKey: (row: T, i: number) => string;
  onRowClick?: (row: T) => void;
  selectedKey?: string | null;
  initialSort?: { key: string; dir: "asc" | "desc" };
  /** persist sort / filter in the URL under this prefix */
  urlKey?: string;
  filterable?: boolean;
  filterPlaceholder?: string;
  filterFn?: (row: T, q: string) => boolean;
  maxHeight?: number | string;
  empty?: ReactNode;
  toolbar?: ReactNode;
  exportName?: string;
  dense?: boolean;
  rowClassName?: (row: T) => string | undefined;
  testId?: string;
  footer?: ReactNode;
}

function cmp(a: unknown, b: unknown): number {
  const an = a === null || a === undefined || (typeof a === "number" && !Number.isFinite(a));
  const bn = b === null || b === undefined || (typeof b === "number" && !Number.isFinite(b));
  if (an && bn) return 0;
  if (an) return 1;
  if (bn) return -1;
  if (typeof a === "number" && typeof b === "number") return a - b;
  return String(a).localeCompare(String(b), undefined, { numeric: true });
}

const HIDE = { md: "max-md:hidden", lg: "max-lg:hidden", xl: "max-xl:hidden" };

export function DataTable<T extends object>({
  rows,
  columns,
  rowKey,
  onRowClick,
  selectedKey,
  initialSort,
  urlKey,
  filterable,
  filterPlaceholder = "Filter…",
  filterFn,
  maxHeight,
  empty,
  toolbar,
  exportName,
  dense = true,
  rowClassName,
  testId,
  footer,
}: Props<T>) {
  const explainOn = useExplainAvailable();
  const [sp, setSp] = useSearchParams();
  const [localSort, setLocalSort] = useState(initialSort ?? null);
  const [localQ, setLocalQ] = useState("");
  const filterRef = useRef<HTMLInputElement>(null);
  const [cursor, setCursor] = useState(-1);
  const bodyRef = useRef<HTMLTableSectionElement>(null);

  const sort = useMemo(() => {
    if (!urlKey) return localSort;
    const s = sp.get(`${urlKey}.sort`);
    if (!s) return initialSort ?? null;
    const [key, dir] = s.split(":");
    return { key, dir: (dir === "asc" ? "asc" : "desc") as "asc" | "desc" };
  }, [urlKey, sp, localSort, initialSort]);
  const q = urlKey ? sp.get(`${urlKey}.q`) ?? "" : localQ;

  const setUrl = (k: string, v: string | null) =>
    setSp(
      (prev) => {
        const n = new URLSearchParams(prev);
        if (v) n.set(k, v);
        else n.delete(k);
        return n;
      },
      { replace: true },
    );
  const setSort = (s: { key: string; dir: "asc" | "desc" } | null) => (urlKey ? setUrl(`${urlKey}.sort`, s ? `${s.key}:${s.dir}` : null) : setLocalSort(s));
  const setQ = (v: string) => (urlKey ? setUrl(`${urlKey}.q`, v || null) : setLocalQ(v));

  const getVal = (c: Column<T>, r: T) => (c.value ? c.value(r) : (r as Record<string, unknown>)[c.key]);

  const shown = useMemo(() => {
    let out = rows;
    if (q) {
      const ql = q.toLowerCase();
      out = out.filter((r) => (filterFn ? filterFn(r, ql) : Object.values(r as Record<string, unknown>).some((v) => typeof v === "string" && v.toLowerCase().includes(ql))));
    }
    if (sort) {
      const c = columns.find((x) => x.key === sort.key);
      if (c) out = [...out].sort((a, b) => (sort.dir === "asc" ? 1 : -1) * cmp(getVal(c, a), getVal(c, b)) || 0);
      // nulls always last
      if (c) out = [...out.filter((r) => getVal(c, r) !== null && getVal(c, r) !== undefined), ...out.filter((r) => getVal(c, r) === null || getVal(c, r) === undefined)];
    }
    return out;
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [rows, q, sort, columns]);

  // "/" focuses the filter; j/k move the cursor; Enter opens the row
  useEffect(() => {
    if (!filterable && !onRowClick) return;
    const h = (e: KeyboardEvent) => {
      const t = e.target as HTMLElement;
      if (t && (t.tagName === "INPUT" || t.tagName === "TEXTAREA" || t.tagName === "SELECT" || t.isContentEditable)) return;
      if (document.querySelector("[role=dialog]")) return;
      if (e.key === "/" && filterable) {
        e.preventDefault();
        filterRef.current?.focus();
      } else if (onRowClick && (e.key === "j" || e.key === "k") && !e.metaKey && !e.ctrlKey) {
        setCursor((c) => Math.max(0, Math.min(shown.length - 1, c + (e.key === "j" ? 1 : -1))));
      } else if (onRowClick && e.key === "Enter" && cursor >= 0 && shown[cursor]) {
        onRowClick(shown[cursor]);
      }
    };
    window.addEventListener("keydown", h);
    return () => window.removeEventListener("keydown", h);
  }, [filterable, onRowClick, shown, cursor]);

  useEffect(() => {
    if (cursor < 0) return;
    bodyRef.current?.querySelectorAll("tr")[cursor]?.scrollIntoView({ block: "nearest" });
  }, [cursor]);

  const exportCsv = () => {
    const esc = (v: unknown) => {
      const s = v === null || v === undefined ? "" : String(v);
      return /[",\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
    };
    const head = columns.map((c) => (typeof c.label === "string" ? c.label : c.key));
    const lines = [head.map(esc).join(",")].concat(shown.map((r) => columns.map((c) => esc(c.csv ? c.csv(r) : getVal(c, r))).join(",")));
    const blob = new Blob([lines.join("\n")], { type: "text/csv" });
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = `${exportName ?? "export"}.csv`;
    a.click();
    URL.revokeObjectURL(a.href);
  };

  const pad = dense ? "px-3 py-[7px]" : "px-3 py-2.5";

  return (
    <div data-testid={testId}>
      {(filterable || toolbar || exportName) && (
        <div className="mb-2.5 flex flex-wrap items-center gap-2">
          {filterable && (
            <div className="relative w-full max-w-[280px]">
              <Search className="pointer-events-none absolute top-1/2 left-2.5 size-3.5 -translate-y-1/2 text-fg-3" />
              <Input ref={filterRef} value={q} onChange={(e) => setQ(e.target.value)} placeholder={filterPlaceholder} className="pl-8" aria-label="Filter rows" />
              <span className="pointer-events-none absolute top-1/2 right-2 -translate-y-1/2 rounded border border-line px-1 text-[10.5px] text-fg-3">/</span>
            </div>
          )}
          {toolbar}
          <div className="ml-auto flex items-center gap-2 text-[12px] text-fg-3">
            <span className="tnum">
              {shown.length.toLocaleString()} {shown.length === 1 ? "row" : "rows"}
            </span>
            {exportName && (
              <button onClick={exportCsv} className="inline-flex items-center gap-1 rounded-md px-1.5 py-1 hover:bg-hover hover:text-fg" title="Export CSV">
                <Download className="size-3.5" /> CSV
              </button>
            )}
          </div>
        </div>
      )}
      <div className="overflow-auto rounded-lg border border-line" style={{ maxHeight }}>
        <table className="w-full border-collapse text-[12.75px]">
          <thead className="sticky top-0 z-[1] bg-subtle">
            <tr>
              {columns.map((c) => {
                const sortable = c.sortable !== false;
                const active = sort?.key === c.key;
                const label = c.term ? (
                  <Explain term={c.term} className="font-medium">
                    {c.label}
                  </Explain>
                ) : (
                  c.label
                );
                return (
                  <th
                    key={c.key}
                    scope="col"
                    aria-sort={active ? (sort!.dir === "asc" ? "ascending" : "descending") : undefined}
                    style={{ width: c.width }}
                    className={cx(
                      "border-b border-line px-3 py-2 text-[11.5px] font-medium whitespace-nowrap text-fg-3",
                      c.align === "right" ? "text-right" : c.align === "center" ? "text-center" : "text-left",
                      c.hideBelow && HIDE[c.hideBelow],
                    )}
                  >
                    <span className={cx("inline-flex items-center gap-1", c.align === "right" && "flex-row-reverse")}>
                      {label}
                      {sortable && (
                        <button
                          aria-label={`Sort by ${typeof c.label === "string" ? c.label : c.key}`}
                          className={cx("rounded p-0.5 hover:bg-hover hover:text-fg", active ? "text-fg" : "text-fg-3/60")}
                          onClick={() => setSort(active ? (sort!.dir === "desc" ? { key: c.key, dir: "asc" } : null) : { key: c.key, dir: "desc" })}
                        >
                          {active ? sort!.dir === "asc" ? <ArrowUp className="size-3" /> : <ArrowDown className="size-3" /> : <ChevronsUpDown className="size-3" />}
                        </button>
                      )}
                    </span>
                  </th>
                );
              })}
            </tr>
          </thead>
          <tbody ref={bodyRef}>
            {shown.map((r, i) => {
              const k = rowKey(r, i);
              return (
                <tr
                  key={k}
                  data-row={k}
                  onClick={onRowClick ? () => onRowClick(r) : undefined}
                  tabIndex={onRowClick ? 0 : undefined}
                  onKeyDown={onRowClick ? (e) => e.key === "Enter" && onRowClick(r) : undefined}
                  className={cx(
                    "border-b border-line last:border-b-0 transition-colors",
                    onRowClick && "cursor-pointer hover:bg-hover",
                    (selectedKey === k || cursor === i) && "bg-accent-soft/60",
                    rowClassName?.(r),
                  )}
                >
                  {columns.map((c) => {
                    const v = getVal(c, r);
                    return (
                      <td
                        key={c.key}
                        data-col={c.key}
                        data-term={c.term}
                        data-source={c.explain ? JSON.stringify(c.explain(r)) : undefined}
                        className={cx(
                          pad,
                          "whitespace-nowrap text-fg",
                          c.align === "right" ? "text-right tnum" : c.align === "center" ? "text-center" : "text-left",
                          c.hideBelow && HIDE[c.hideBelow],
                          c.className,
                        )}
                      >
                        {(() => {
                          const content = c.render ? c.render(r) : formatByKey(c.key, v);
                          const src = c.explain?.(r);
                          return src && explainOn ? <ExplainCell source={src}>{content}</ExplainCell> : content;
                        })()}
                      </td>
                    );
                  })}
                </tr>
              );
            })}
          </tbody>
        </table>
        {shown.length === 0 && (empty ?? <EmptyState title={q ? "No rows match your filter" : "Nothing here yet"} body={q ? "Try a different search term, or clear the filter." : undefined} />)}
      </div>
      {footer}
    </div>
  );
}

/** A table number that opens its number-level explanation (only rendered when /api/explain is deployed). */
function ExplainCell({ source, children }: { source: ExplainRef; children: ReactNode }) {
  const { openExplain } = useExplainDrawer();
  return (
    <button
      type="button"
      data-testid="explain-cell"
      title="Explain this number"
      className="rounded-sm decoration-accent/40 decoration-dotted underline-offset-2 hover:underline focus-visible:underline focus-visible:outline-none"
      onClick={(e) => {
        e.stopPropagation();
        openExplain(source);
      }}
      onKeyDown={(e) => (e.key === "Enter" || e.key === " ") && e.stopPropagation()}
    >
      {children}
    </button>
  );
}
