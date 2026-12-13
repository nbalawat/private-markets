/* Chart kit. Rules (dataviz skill): validated categorical palette in fixed slot order (--s1..--s8, light + dark
   steps), one y-axis per chart (never dual), 2px lines, <=24px bars with 4px rounded data ends, recessive hairline
   grid, a legend for >=2 series, crosshair tooltip on lines / per-mark tooltip on bars, and a table view for every
   chart (relief for the sub-3:1 light-mode slots). Text always wears text tokens, never the series colour. */
import { useMemo, useState, type ReactNode } from "react";
import {
  Area,
  Bar,
  CartesianGrid,
  Cell,
  ComposedChart,
  LabelList,
  Line,
  ReferenceArea,
  ReferenceDot,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { BarChart3, Table2 } from "lucide-react";
import { quarterShort } from "@/lib/format";
import { useExplainAvailable, type ExplainRef } from "@/lib/explain";
import { useExplainDrawer } from "./ExplainDrawer";
import { Card, cx } from "./ui";

export const SERIES = ["var(--s1)", "var(--s2)", "var(--s3)", "var(--s4)", "var(--s5)", "var(--s6)", "var(--s7)", "var(--s8)"];
export const TOTAL = "var(--fg-3)";

export interface SeriesDef {
  key: string;
  label: string;
  color?: string;
  dashed?: boolean;
}

/* ------------------------------------------------------------------------------------ frame */
export function Legend({ items }: { items: { label: string; color: string; dashed?: boolean; kind?: "line" | "box" }[] }) {
  if (items.length < 2) return null;
  return (
    <div className="flex flex-wrap items-center gap-x-3.5 gap-y-1 text-[11.5px] text-fg-2" aria-label="Legend">
      {items.map((it) => (
        <span key={it.label} className="inline-flex items-center gap-1.5">
          {it.kind === "box" ? (
            <span className="inline-block size-2.5 rounded-[3px]" style={{ background: it.color }} />
          ) : (
            <span className="inline-block h-0.5 w-3.5 rounded-full" style={{ background: it.dashed ? `repeating-linear-gradient(90deg, ${it.color} 0 4px, transparent 4px 6px)` : it.color }} />
          )}
          {it.label}
        </span>
      ))}
    </div>
  );
}

export function ChartFrame({
  title,
  sub,
  legend,
  table,
  right,
  children,
  className,
  testId,
}: {
  title: ReactNode;
  sub?: ReactNode;
  legend?: { label: string; color: string; dashed?: boolean; kind?: "line" | "box" }[];
  table?: { columns: { key: string; label: string; fmt?: (v: unknown) => string }[]; rows: object[] };
  right?: ReactNode;
  children: ReactNode;
  className?: string;
  testId?: string;
}) {
  const [view, setView] = useState<"chart" | "table">("chart");
  return (
    <Card className={cx("flex flex-col", className)} data-testid={testId}>
      <div className="mb-2 flex items-start justify-between gap-3">
        <div className="min-w-0">
          <h3 className="text-[13.5px] font-semibold tracking-tight text-fg">{title}</h3>
          {sub && <p className="mt-0.5 text-[12px] text-fg-3">{sub}</p>}
        </div>
        <div className="flex shrink-0 items-center gap-1.5">
          {right}
          {table && (
            <button
              onClick={() => setView((v) => (v === "chart" ? "table" : "chart"))}
              className="inline-flex size-7 items-center justify-center rounded-md text-fg-3 hover:bg-hover hover:text-fg"
              aria-label={view === "chart" ? "Show as table" : "Show as chart"}
              title={view === "chart" ? "Show as table" : "Show as chart"}
            >
              {view === "chart" ? <Table2 className="size-3.5" /> : <BarChart3 className="size-3.5" />}
            </button>
          )}
        </div>
      </div>
      {legend && view === "chart" && (
        <div className="mb-2">
          <Legend items={legend} />
        </div>
      )}
      <div className="min-h-0 flex-1">
        {view === "chart" || !table ? (
          children
        ) : (
          <div className="max-h-[260px] overflow-auto rounded-md border border-line">
            <table className="w-full text-[12px]">
              <thead className="sticky top-0 bg-subtle">
                <tr>
                  {table.columns.map((c, i) => (
                    <th key={c.key} className={cx("px-2.5 py-1.5 font-medium text-fg-3", i ? "text-right" : "text-left")}>
                      {c.label}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {(table.rows as Record<string, unknown>[]).map((r, ri) => (
                  <tr key={ri} className="border-t border-line">
                    {table.columns.map((c, i) => (
                      <td key={c.key} className={cx("px-2.5 py-1 tnum", i ? "text-right" : "text-left")}>
                        {c.fmt ? c.fmt(r[c.key]) : String(r[c.key] ?? "—")}
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </Card>
  );
}

/* ------------------------------------------------------------------------------------ tooltip */
interface TipPayload {
  dataKey?: string | number;
  name?: string;
  value?: number;
  color?: string;
  payload?: Record<string, unknown>;
}

function ChartTip({ active, payload, label, fmt, labelFmt, names }: { active?: boolean; payload?: TipPayload[]; label?: string; fmt: (v: number, key: string) => string; labelFmt?: (l: string) => string; names: Record<string, string> }) {
  if (!active || !payload?.length) return null;
  const rows = payload.filter((p) => p.value !== null && p.value !== undefined && !String(p.dataKey).startsWith("_"));
  if (!rows.length) return null;
  return (
    <div className="min-w-[160px] rounded-lg border border-line bg-surface px-3 py-2 text-[12px] shadow-pop">
      <div className="mb-1 font-medium text-fg">{labelFmt ? labelFmt(String(label)) : label}</div>
      {rows.map((p) => (
        <div key={String(p.dataKey)} className="flex items-center justify-between gap-4 py-0.5">
          <span className="inline-flex items-center gap-1.5 text-fg-2">
            <span className="inline-block size-2 rounded-full" style={{ background: p.color }} />
            {names[String(p.dataKey)] ?? p.name}
          </span>
          <span className="font-medium text-fg tnum">{fmt(Number(p.value), String(p.dataKey))}</span>
        </div>
      ))}
    </div>
  );
}

/* ------------------------------------------------------------------------------------ time series */
export function TimeSeries({
  data,
  x = "as_of_date",
  series,
  yFormat,
  height = 220,
  refLines,
  area = false,
  markers,
  xFormat = quarterShort,
  zeroLine,
  domain,
  shade,
  explain,
}: {
  data: object[];
  x?: string;
  series: SeriesDef[];
  yFormat: (v: number) => string;
  height?: number;
  refLines?: { y: number; label: string }[];
  area?: boolean;
  markers?: { x: string; y: number; label: string }[];
  xFormat?: (v: string) => string;
  zeroLine?: boolean;
  domain?: [number | "auto" | "dataMin" | "dataMax", number | "auto" | "dataMin" | "dataMax"];
  /** shaded x-range with a label (e.g. the "not meaningful" early-IRR window) */
  shade?: { x1: string; x2: string; label: string };
  /** (metric, gold table, row grain) behind a point: clicking a point opens "Explain this number" (first series) */
  explain?: (row: Record<string, unknown>, seriesKey: string) => ExplainRef | null;
}) {
  const names = Object.fromEntries(series.map((s) => [s.key, s.label]));
  const explainOn = useExplainAvailable() && !!explain;
  const { openExplain } = useExplainDrawer();
  const primary = series.find((s) => !s.key.endsWith("__nm"))?.key ?? series[0]?.key;
  return (
    <div style={{ height }} className="w-full">
      <ResponsiveContainer width="100%" height="100%">
        <ComposedChart
          data={data}
          margin={{ top: 8, right: 12, bottom: 0, left: 0 }}
          style={explainOn ? { cursor: "pointer" } : undefined}
          onClick={
            explainOn
              ? (st: { activePayload?: { payload: Record<string, unknown> }[] } | null) => {
                  const row = st?.activePayload?.[0]?.payload;
                  const ref = row && primary ? explain!(row, primary) : null;
                  if (ref) openExplain(ref);
                }
              : undefined
          }
        >
          <CartesianGrid vertical={false} strokeWidth={1} />
          <XAxis dataKey={x} tickFormatter={xFormat} tickLine={false} axisLine={{ strokeWidth: 1 }} minTickGap={28} tickMargin={6} />
          <YAxis tickFormatter={yFormat} tickLine={false} axisLine={false} width={58} domain={domain ?? ["auto", "auto"]} allowDataOverflow={!!domain && typeof domain[0] === "number"} />
          {shade && (
            <ReferenceArea
              x1={shade.x1}
              x2={shade.x2}
              fill="var(--subtle)"
              fillOpacity={0.9}
              ifOverflow="hidden"
              label={{ value: shade.label, position: "insideTop", fontSize: 11, fill: "var(--fg-3)" }}
            />
          )}
          <Tooltip
            cursor={{ stroke: "var(--axis)", strokeWidth: 1 }}
            content={(p) => <ChartTip {...(p as object)} fmt={(v) => yFormat(v)} names={names} labelFmt={(l) => xFormat(l)} />}
            isAnimationActive={false}
          />
          {zeroLine && <ReferenceLine y={0} stroke="var(--axis)" strokeWidth={1} />}
          {refLines?.map((r) => (
            <ReferenceLine
              key={r.label}
              y={r.y}
              stroke="var(--ref)"
              strokeDasharray="6 4"
              strokeWidth={1.5}
              ifOverflow="extendDomain"
              label={(p: { viewBox?: { x?: number; y?: number; width?: number } }) => (
                <text x={(p.viewBox?.x ?? 0) + (p.viewBox?.width ?? 0) - 4} y={(p.viewBox?.y ?? 0) - 5} textAnchor="end" fontSize={11} fill="var(--fg-2)" stroke="var(--surface)" strokeWidth={4} paintOrder="stroke" strokeLinejoin="round">
                  {r.label}
                </text>
              )}
            />
          ))}
          {series.map((s, i) =>
            area ? (
              <Area
                key={s.key}
                type="monotone"
                dataKey={s.key}
                name={s.label}
                stroke={s.color ?? SERIES[i]}
                fill={s.color ?? SERIES[i]}
                fillOpacity={0.1}
                strokeWidth={2}
                dot={false}
                activeDot={{ r: 4, stroke: "var(--surface)", strokeWidth: 2 }}
                isAnimationActive={false}
                connectNulls
              />
            ) : (
              <Line
                key={s.key}
                type="monotone"
                dataKey={s.key}
                name={s.label}
                stroke={s.color ?? SERIES[i]}
                strokeWidth={2}
                strokeDasharray={s.dashed ? "5 4" : undefined}
                strokeLinecap="round"
                strokeLinejoin="round"
                dot={false}
                activeDot={{ r: 4, stroke: "var(--surface)", strokeWidth: 2 }}
                isAnimationActive={false}
                connectNulls
              />
            ),
          )}
          {markers?.map((m) => (
            <ReferenceDot key={m.x + m.label} x={m.x} y={m.y} r={5} fill="var(--warn)" stroke="var(--surface)" strokeWidth={2} ifOverflow="extendDomain" />
          ))}
        </ComposedChart>
      </ResponsiveContainer>
    </div>
  );
}

/* ------------------------------------------------------------------------------------ IRR with NM window */
/**
 * Since-inception IRR is "not meaningful" early in a fund's life (industry practice: first ~2 years / 8 quarters).
 * The NM window is drawn grey and dashed under a shaded "NM" band, and the y-axis is scaled to the meaningful data only.
 */
export function IrrChart({ data, series, height = 220, nmQuarters = 8, yFormat, explain }: { data: object[]; series: SeriesDef[]; height?: number; nmQuarters?: number; yFormat: (v: number) => string; explain?: (row: Record<string, unknown>, seriesKey: string) => ExplainRef | null }) {
  const { rows, domain, shade, allSeries } = useMemo(() => {
    const src = data as Record<string, unknown>[];
    const nm = Math.min(nmQuarters, src.length);
    const rows = src.map((r, i) => {
      const o: Record<string, unknown> = { as_of_date: r.as_of_date };
      for (const s of series) {
        const v = r[s.key] as number | null | undefined;
        if (i < nm) o[`${s.key}__nm`] = v ?? null;
        if (i >= nm - 1) o[s.key] = i === nm - 1 && nm < src.length ? v ?? null : i >= nm ? v ?? null : null;
      }
      return o;
    });
    const vals = rows.slice(nm).flatMap((r) => series.map((s) => r[s.key] as number | null)).filter((v): v is number => v != null && Number.isFinite(v));
    let domain: [number, number] | undefined;
    if (vals.length) {
      const lo = Math.min(0, ...vals);
      const hi = Math.max(0, ...vals);
      const pad = (hi - lo) * 0.15 || 0.05;
      domain = [lo < 0 ? lo - pad : 0, hi + pad];
    }
    const shade = nm > 1 ? { x1: String(src[0].as_of_date), x2: String(src[nm - 1].as_of_date), label: "NM" } : undefined;
    const allSeries: SeriesDef[] = [
      ...series.map((s) => ({ key: `${s.key}__nm`, label: `${s.label} (not meaningful)`, color: "var(--fg-3)", dashed: true })),
      ...series,
    ];
    return { rows, domain, shade, allSeries };
  }, [data, series, nmQuarters]);
  return <TimeSeries data={rows} series={allSeries} yFormat={yFormat} height={height} zeroLine domain={domain} shade={shade} explain={explain} />;
}

/* ------------------------------------------------------------------------------------ stacked area */
export function StackedArea({ data, x = "as_of_date", series, yFormat, height = 220 }: { data: object[]; x?: string; series: SeriesDef[]; yFormat: (v: number) => string; height?: number }) {
  const names = Object.fromEntries(series.map((s) => [s.key, s.label]));
  return (
    <div style={{ height }}>
      <ResponsiveContainer width="100%" height="100%">
        <ComposedChart data={data} margin={{ top: 8, right: 12, bottom: 0, left: 0 }}>
          <CartesianGrid vertical={false} />
          <XAxis dataKey={x} tickFormatter={quarterShort} tickLine={false} minTickGap={28} tickMargin={6} />
          <YAxis tickFormatter={yFormat} tickLine={false} axisLine={false} width={58} />
          <Tooltip cursor={{ stroke: "var(--axis)" }} content={(p) => <ChartTip {...(p as object)} fmt={yFormat} names={names} labelFmt={quarterShort} />} isAnimationActive={false} />
          {series.map((s, i) => (
            <Area
              key={s.key}
              type="monotone"
              stackId="1"
              dataKey={s.key}
              name={s.label}
              stroke={s.color ?? SERIES[i]}
              fill={s.color ?? SERIES[i]}
              fillOpacity={0.18}
              strokeWidth={2}
              isAnimationActive={false}
              activeDot={{ r: 4, stroke: "var(--surface)", strokeWidth: 2 }}
            />
          ))}
        </ComposedChart>
      </ResponsiveContainer>
    </div>
  );
}

/* ------------------------------------------------------------------------------------ columns (diverging, one axis) */
export function Columns({
  data,
  x,
  series,
  yFormat,
  height = 220,
  xFormat = quarterShort,
  stacked = true,
  line,
}: {
  data: object[];
  x: string;
  series: SeriesDef[];
  yFormat: (v: number) => string;
  height?: number;
  xFormat?: (v: string) => string;
  stacked?: boolean;
  line?: SeriesDef;
}) {
  const names = Object.fromEntries([...series, ...(line ? [line] : [])].map((s) => [s.key, s.label]));
  return (
    <div style={{ height }}>
      <ResponsiveContainer width="100%" height="100%">
        <ComposedChart data={data} margin={{ top: 8, right: 12, bottom: 0, left: 0 }} stackOffset="sign" barGap={2}>
          <CartesianGrid vertical={false} />
          <XAxis dataKey={x} tickFormatter={xFormat} tickLine={false} minTickGap={20} tickMargin={6} />
          <YAxis tickFormatter={yFormat} tickLine={false} axisLine={false} width={58} />
          <Tooltip cursor={{ fill: "var(--hover)" }} content={(p) => <ChartTip {...(p as object)} fmt={yFormat} names={names} labelFmt={xFormat} />} isAnimationActive={false} />
          <ReferenceLine y={0} stroke="var(--axis)" />
          {series.map((s, i) => (
            <Bar key={s.key} dataKey={s.key} name={s.label} stackId={stacked ? "a" : undefined} fill={s.color ?? SERIES[i]} maxBarSize={24} isAnimationActive={false} radius={[4, 4, 0, 0]}>
              {(data as Record<string, unknown>[]).map((d, j) => (
                <Cell key={j} radius={(Number(d[s.key]) < 0 ? [0, 0, 4, 4] : [4, 4, 0, 0]) as unknown as number} />
              ))}
            </Bar>
          ))}
          {line && <Line type="monotone" dataKey={line.key} name={line.label} stroke={line.color ?? "var(--fg-2)"} strokeWidth={2} dot={{ r: 3, fill: "var(--fg-2)", stroke: "var(--surface)", strokeWidth: 2 }} isAnimationActive={false} />}
        </ComposedChart>
      </ResponsiveContainer>
    </div>
  );
}

/* ------------------------------------------------------------------------------------ waterfall */
export interface WaterfallStep {
  key: string;
  label: string;
  value: number;
  total?: boolean;
}

export function Waterfall({ steps, format, height = 260, onSelect, selected }: { steps: WaterfallStep[]; format: (v: number) => string; height?: number; onSelect?: (s: WaterfallStep) => void; selected?: string | null }) {
  const data = useMemo(() => {
    let run = 0;
    return steps.map((s) => {
      if (s.total) {
        run = s.value;
        return { ...s, _base: 0, bar: s.value, end: s.value };
      }
      const start = run;
      run += s.value;
      return { ...s, _base: Math.min(start, run), bar: Math.abs(s.value), end: run };
    });
  }, [steps]);
  const color = (s: WaterfallStep) => (s.total ? TOTAL : s.value >= 0 ? "var(--s1)" : "var(--s8)");
  // Floating bridge: zoom the axis onto the range the running NAV moves through so the deltas are legible;
  // opening/closing totals are drawn from the axis floor (a broken-axis convention, labelled with their values).
  const domain = useMemo<[number, number]>(() => {
    const lows = data.map((d) => (d.total ? d.value : d._base));
    const highs = data.map((d) => (d.total ? d.value : d._base + d.bar));
    const lo = Math.min(...lows);
    const hi = Math.max(...highs);
    const pad = (hi - lo) * 0.25 || Math.abs(hi) * 0.1 || 1;
    const floor = lo - pad <= 0 || lo <= 0 ? Math.min(0, lo - pad) : lo - pad;
    return [floor, hi + pad * 0.4];
  }, [data]);
  return (
    <div style={{ height }} data-testid="nav-bridge-chart">
      <ResponsiveContainer width="100%" height="100%">
        <ComposedChart data={data} margin={{ top: 22, right: 8, bottom: 0, left: 0 }}>
          <CartesianGrid vertical={false} />
          <XAxis dataKey="label" tickLine={false} interval={0} tick={{ fontSize: 11 }} tickMargin={6} />
          <YAxis tickFormatter={format} tickLine={false} axisLine={false} width={62} domain={domain} allowDataOverflow />
          <Tooltip
            cursor={{ fill: "var(--hover)" }}
            isAnimationActive={false}
            content={({ active, payload }) => {
              if (!active || !payload?.length) return null;
              const d = payload[0].payload as WaterfallStep & { end: number };
              return (
                <div className="rounded-lg border border-line bg-surface px-3 py-2 text-[12px] shadow-pop">
                  <div className="font-medium text-fg">{d.label}</div>
                  <div className="mt-0.5 tnum text-fg-2">
                    {d.total ? format(d.value) : `${d.value >= 0 ? "+" : ""}${format(d.value)}`}
                    {!d.total && <span className="ml-2 text-fg-3">→ {format(d.end)}</span>}
                  </div>
                  {onSelect && !d.total && <div className="mt-1 text-[11px] text-accent">Click to see what drove it</div>}
                </div>
              );
            }}
          />
          <Bar dataKey="_base" stackId="w" fill="transparent" isAnimationActive={false} />
          <Bar
            dataKey="bar"
            stackId="w"
            maxBarSize={40}
            radius={[3, 3, 3, 3]}
            isAnimationActive={false}
            onClick={(d: unknown) => {
              const s = d as { payload?: WaterfallStep } & WaterfallStep;
              const step = s.payload ?? s;
              if (onSelect && !step.total) onSelect(step);
            }}
            style={{ cursor: onSelect ? "pointer" : undefined }}
          >
            {data.map((d) => (
              <Cell key={d.key} fill={color(d)} fillOpacity={selected && selected !== d.key ? 0.35 : 1} data-testid={`bridge-bar-${d.key}`} />
            ))}
            <LabelList
              dataKey="value"
              position="top"
              content={(p: { x?: number | string; y?: number | string; width?: number | string; value?: number | string; index?: number }) => {
                const d = data[p.index ?? 0];
                if (!d) return null;
                const x = Number(p.x) + Number(p.width) / 2;
                return (
                  <text x={x} y={Number(p.y) - 6} textAnchor="middle" fontSize={11} fill="var(--fg-2)" className="tnum">
                    {d.total ? format(d.value) : `${d.value >= 0 ? "+" : "−"}${format(Math.abs(d.value))}`}
                  </text>
                );
              }}
            />
          </Bar>
        </ComposedChart>
      </ResponsiveContainer>
    </div>
  );
}

/* ------------------------------------------------------------------------------------ horizontal bar list (HTML) */
export function BarList({
  items,
  format,
  onSelect,
  color = "var(--s1)",
  max,
  testId,
  limit,
}: {
  items: { key: string; label: ReactNode; value: number; sub?: ReactNode; share?: number | null }[];
  format: (v: number) => string;
  onSelect?: (key: string) => void;
  color?: string;
  max?: number;
  testId?: string;
  limit?: number;
}) {
  const [all, setAll] = useState(false);
  const top = Math.max(max ?? 0, ...items.map((i) => Math.abs(i.value)), 1);
  const shown = limit && !all ? items.slice(0, limit) : items;
  return (
    <div className="space-y-1" data-testid={testId}>
      {shown.map((it) => (
        <button
          key={it.key}
          type="button"
          onClick={onSelect ? () => onSelect(it.key) : undefined}
          className={cx("group grid w-full grid-cols-[minmax(110px,38%)_1fr_auto] items-center gap-3 rounded-md px-1.5 py-1 text-left", onSelect ? "hover:bg-hover" : "cursor-default")}
          title={typeof it.label === "string" ? `${it.label}: ${format(it.value)}` : undefined}
        >
          <span className="min-w-0 truncate text-[12.5px] text-fg">
            {it.label}
            {it.sub && <span className="ml-1.5 text-[11.5px] text-fg-3">{it.sub}</span>}
          </span>
          <span className="relative h-3 rounded-[3px] bg-subtle">
            <span className="absolute inset-y-0 left-0 rounded-r-[4px] rounded-l-[2px]" style={{ width: `${Math.max(1.5, (Math.abs(it.value) / top) * 100)}%`, background: color }} />
          </span>
          <span className="w-[86px] text-right text-[12.5px] font-medium text-fg tnum">
            {format(it.value)}
            {it.share !== undefined && it.share !== null && <span className="ml-1 text-[11px] font-normal text-fg-3">{(it.share * 100).toFixed(0)}%</span>}
          </span>
        </button>
      ))}
      {limit && items.length > limit && (
        <button className="px-1.5 pt-1 text-[12px] font-medium text-accent hover:underline" onClick={() => setAll((a) => !a)}>
          {all ? "Show less" : `Show all ${items.length}`}
        </button>
      )}
    </div>
  );
}

/* ------------------------------------------------------------------------------------ sparkline */
export function Sparkline({ values, width = 96, height = 28, color = "var(--fg-3)", accent = "var(--accent)" }: { values: (number | null | undefined)[]; width?: number; height?: number; color?: string; accent?: string }) {
  const pts = values.map((v, i) => ({ i, v })).filter((p): p is { i: number; v: number } => typeof p.v === "number" && Number.isFinite(p.v));
  if (pts.length < 2) return null;
  const min = Math.min(...pts.map((p) => p.v));
  const max = Math.max(...pts.map((p) => p.v));
  const span = max - min || 1;
  const n = values.length - 1 || 1;
  const xy = pts.map((p) => [2 + (p.i / n) * (width - 6), 3 + (1 - (p.v - min) / span) * (height - 6)] as const);
  const d = xy.map(([x, y], i) => `${i ? "L" : "M"}${x.toFixed(1)},${y.toFixed(1)}`).join(" ");
  const [lx, ly] = xy[xy.length - 1];
  return (
    <svg width={width} height={height} viewBox={`0 0 ${width} ${height}`} aria-hidden className="overflow-visible">
      <path d={d} fill="none" stroke={color} strokeWidth={1.5} strokeLinecap="round" strokeLinejoin="round" />
      <circle cx={lx} cy={ly} r={3} fill={accent} stroke="var(--surface)" strokeWidth={1.5} />
    </svg>
  );
}

/* ------------------------------------------------------------------------------------ small figures */
/** Peer quartile strip: 4 cells, filled cell = quartile (1 = top). */
export function QuartileStrip({ q, label }: { q: number | null | undefined; label?: string }) {
  if (!q) return <span className="text-fg-3">—</span>;
  const tone = q === 1 ? "var(--s1)" : q === 2 ? "var(--s1)" : q === 3 ? "var(--fg-3)" : "var(--fg-3)";
  return (
    <span className="inline-flex items-center gap-1.5" title={`${label ?? "Peer"} quartile ${q} (1 = top)`} aria-label={`Quartile ${q} of 4`}>
      <span className="inline-flex gap-[2px]">
        {[1, 2, 3, 4].map((c) => (
          <span key={c} className="h-2.5 w-2 rounded-[2px]" style={{ background: c === q ? tone : "var(--line)", opacity: c === q ? (q <= 2 ? 1 : 0.9) : 1 }} />
        ))}
      </span>
      <span className="text-[12px] font-medium text-fg tnum">Q{q}</span>
    </span>
  );
}

/** Covenant headroom bullet: scale -50%..+50%, zero line, 10% early-warning tick; status shown with label too. */
export function HeadroomBullet({ value, width = 120 }: { value: number | null | undefined; width?: number }) {
  if (value === null || value === undefined || !Number.isFinite(value)) return <span className="text-fg-3">—</span>;
  const clamp = Math.max(-0.5, Math.min(0.5, value));
  const pos = (v: number) => ((v + 0.5) / 1) * 100;
  const state = value < 0 ? "bad" : value < 0.1 ? "warn" : "good";
  const fill = state === "bad" ? "var(--bad)" : state === "warn" ? "var(--warn)" : "var(--s1)";
  const left = Math.min(pos(0), pos(clamp));
  const w = Math.abs(pos(clamp) - pos(0));
  return (
    <span className="inline-flex items-center gap-2" aria-label={`Headroom ${(value * 100).toFixed(1)}%`}>
      <span className="relative inline-block h-2.5 rounded-full bg-subtle" style={{ width }}>
        <span className="absolute inset-y-0 rounded-full" style={{ left: `${left}%`, width: `${Math.max(w, 1.5)}%`, background: fill }} />
        <span className="absolute -inset-y-0.5 w-px bg-fg-2" style={{ left: `${pos(0)}%` }} />
        <span className="absolute -inset-y-0.5 w-px bg-fg-3/60" style={{ left: `${pos(0.1)}%` }} />
      </span>
      <span className={cx("w-[52px] text-right text-[12px] font-medium tnum", state === "bad" ? "text-bad-fg" : state === "warn" ? "text-warn-fg" : "text-fg")}>{(value * 100).toFixed(1)}%</span>
    </span>
  );
}

/** Thin segmented bar (one whole split into parts) with legend below. */
export function SegmentBar({ parts, format }: { parts: { label: string; value: number; color: string }[]; format: (v: number) => string }) {
  const total = parts.reduce((a, p) => a + Math.max(0, p.value), 0) || 1;
  return (
    <div>
      <div className="flex h-2 w-full gap-[2px] overflow-hidden rounded-full">
        {parts
          .filter((p) => p.value > 0)
          .map((p) => (
            <span key={p.label} style={{ width: `${(p.value / total) * 100}%`, background: p.color }} className="h-full first:rounded-l-full last:rounded-r-full" title={`${p.label}: ${format(p.value)}`} />
          ))}
      </div>
      <div className="mt-2 flex flex-wrap gap-x-4 gap-y-1 text-[12px]">
        {parts.map((p) => (
          <span key={p.label} className="inline-flex items-center gap-1.5 text-fg-2">
            <span className="size-2 rounded-[2px]" style={{ background: p.color }} />
            {p.label}
            <span className="font-medium text-fg tnum">{format(p.value)}</span>
            <span className="text-fg-3 tnum">{((p.value / total) * 100).toFixed(0)}%</span>
          </span>
        ))}
      </div>
    </div>
  );
}
