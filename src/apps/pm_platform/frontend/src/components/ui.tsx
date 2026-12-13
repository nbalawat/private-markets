import { forwardRef, type ButtonHTMLAttributes, type HTMLAttributes, type InputHTMLAttributes, type ReactNode, type SelectHTMLAttributes, type TextareaHTMLAttributes } from "react";
import { useSearchParams } from "react-router-dom";
import { AlertTriangle, ArrowDownRight, ArrowUpRight, CheckCircle2, CircleAlert, Info, Loader2, Minus, RefreshCw, Sparkles, type LucideIcon } from "lucide-react";
import { errorMessage } from "@/lib/api";
import type { Severity } from "@/lib/types";

export function cx(...c: (string | false | null | undefined)[]): string {
  return c.filter(Boolean).join(" ");
}

/* ------------------------------------------------------------------------------------ buttons */
type BtnVariant = "primary" | "secondary" | "ghost" | "danger" | "subtle";
const BTN: Record<BtnVariant, string> = {
  primary: "bg-accent text-accent-fg hover:bg-accent-hover shadow-card",
  secondary: "bg-surface text-fg border border-line-strong hover:bg-hover shadow-card",
  ghost: "text-fg-2 hover:bg-hover hover:text-fg",
  subtle: "bg-subtle text-fg hover:bg-hover",
  danger: "bg-bad text-white hover:opacity-90",
};

export const Button = forwardRef<HTMLButtonElement, ButtonHTMLAttributes<HTMLButtonElement> & { variant?: BtnVariant; size?: "sm" | "md"; icon?: LucideIcon; loading?: boolean }>(
  function Button({ variant = "secondary", size = "md", icon: Icon, loading, className, children, disabled, ...rest }, ref) {
    return (
      <button
        ref={ref}
        className={cx(
          "inline-flex select-none items-center justify-center gap-1.5 whitespace-nowrap rounded-lg font-medium transition-colors disabled:cursor-not-allowed disabled:opacity-50",
          size === "sm" ? "h-7 px-2.5 text-[12.5px]" : "h-8 px-3 text-[13px]",
          BTN[variant],
          className,
        )}
        disabled={disabled || loading}
        {...rest}
      >
        {loading ? <Loader2 className="size-3.5 animate-spin" /> : Icon ? <Icon className="size-3.5" strokeWidth={2} /> : null}
        {children}
      </button>
    );
  },
);

export function IconButton({ icon: Icon, label, className, active, ...rest }: ButtonHTMLAttributes<HTMLButtonElement> & { icon: LucideIcon; label: string; active?: boolean }) {
  return (
    <button
      aria-label={label}
      title={label}
      className={cx("inline-flex size-8 items-center justify-center rounded-lg text-fg-2 transition-colors hover:bg-hover hover:text-fg", active && "bg-hover text-fg", className)}
      {...rest}
    >
      <Icon className="size-4" strokeWidth={1.8} />
    </button>
  );
}

export function Kbd({ children, className }: { children: ReactNode; className?: string }) {
  return <kbd className={cx("inline-flex h-5 min-w-5 items-center justify-center rounded border border-line bg-subtle px-1 font-sans text-[11px] font-medium text-fg-3", className)}>{children}</kbd>;
}

/* ------------------------------------------------------------------------------------ layout */
export function Card({ children, className, pad = true, ...rest }: { children: ReactNode; className?: string; pad?: boolean } & HTMLAttributes<HTMLDivElement>) {
  return (
    <div className={cx("rounded-xl border border-line bg-surface shadow-card", pad && "p-4", className)} {...rest}>
      {children}
    </div>
  );
}

export function CardTitle({ title, sub, right, className }: { title: ReactNode; sub?: ReactNode; right?: ReactNode; className?: string }) {
  return (
    <div className={cx("mb-3 flex items-start justify-between gap-3", className)}>
      <div className="min-w-0">
        <h3 className="text-[13.5px] font-semibold tracking-tight text-fg">{title}</h3>
        {sub && <p className="mt-0.5 text-[12px] text-fg-3">{sub}</p>}
      </div>
      {right && <div className="flex shrink-0 items-center gap-2">{right}</div>}
    </div>
  );
}

export function PageHeader({ title, sub, eyebrow, right, chips }: { title: ReactNode; sub?: ReactNode; eyebrow?: ReactNode; right?: ReactNode; chips?: ReactNode }) {
  return (
    <div className="mb-5 flex flex-wrap items-end justify-between gap-4">
      <div className="min-w-0">
        {eyebrow && <div className="mb-1 text-[12px] font-medium text-fg-3">{eyebrow}</div>}
        <h1 className="flex flex-wrap items-center gap-2 text-[22px] font-semibold tracking-[-0.015em] text-fg">{title}</h1>
        {sub && <p className="mt-1 max-w-3xl text-[13px] text-fg-2">{sub}</p>}
        {chips && <div className="mt-2 flex flex-wrap items-center gap-1.5">{chips}</div>}
      </div>
      {right && <div className="flex flex-wrap items-center gap-2">{right}</div>}
    </div>
  );
}

/* ------------------------------------------------------------------------------------ chips */
type Tone = "neutral" | "accent" | "good" | "warn" | "bad" | "info";
const TONE: Record<Tone, string> = {
  neutral: "bg-subtle text-fg-2 border-line",
  accent: "bg-accent-soft text-accent border-transparent",
  good: "bg-good-soft text-good-fg border-transparent",
  warn: "bg-warn-soft text-warn-fg border-transparent",
  bad: "bg-bad-soft text-bad-fg border-transparent",
  info: "bg-info-soft text-fg-2 border-transparent",
};

export function Chip({ tone = "neutral", children, icon: Icon, className, title }: { tone?: Tone; children: ReactNode; icon?: LucideIcon; className?: string; title?: string }) {
  return (
    <span title={title} className={cx("inline-flex h-5 items-center gap-1 whitespace-nowrap rounded-md border px-1.5 text-[11.5px] font-medium", TONE[tone], className)}>
      {Icon && <Icon className="size-3" strokeWidth={2.2} />}
      {children}
    </span>
  );
}

export const SEVERITY: Record<Severity, { tone: Tone; icon: LucideIcon; label: string }> = {
  action: { tone: "bad", icon: CircleAlert, label: "Action" },
  warning: { tone: "warn", icon: AlertTriangle, label: "Watch" },
  positive: { tone: "good", icon: CheckCircle2, label: "Positive" },
  info: { tone: "info", icon: Info, label: "Info" },
};

export function SeverityChip({ severity }: { severity: Severity }) {
  const s = SEVERITY[severity] ?? SEVERITY.info;
  return (
    <Chip tone={s.tone} icon={s.icon}>
      {s.label}
    </Chip>
  );
}

const STATUS_TONE: Record<string, Tone> = {
  DRAFT: "neutral",
  APPROVED: "accent",
  PUBLISHED: "good",
  CANCELLED: "bad",
  OPEN: "warn",
  IN_PROGRESS: "accent",
  AWAITING_LP: "info",
  RESOLVED: "good",
  PASS: "good",
  WARN: "warn",
  FAIL: "bad",
  PERFORMING: "good",
  WATCHLIST: "warn",
  NON_ACCRUAL: "bad",
  DEFAULTED: "bad",
  INVESTING: "accent",
  HOLDING: "info",
  HARVESTING: "good",
  LIQUIDATED: "neutral",
  BREACH: "bad",
  HIGH: "bad",
  URGENT: "bad",
};

export function StatusChip({ status, label }: { status?: string | null; label?: string }) {
  if (!status) return <span className="text-fg-3">—</span>;
  const tone = STATUS_TONE[status.toUpperCase()] ?? "neutral";
  const icon = tone === "bad" ? CircleAlert : tone === "warn" ? AlertTriangle : tone === "good" ? CheckCircle2 : undefined;
  return (
    <Chip tone={tone} icon={icon}>
      {label ?? status.replace(/_/g, " ").toLowerCase().replace(/^\w/, (c) => c.toUpperCase())}
    </Chip>
  );
}

/** Signed delta with direction arrow; colour = direction x whether up is good; always paired with an icon. */
export function Delta({ value, text, upIsGood = true, suffix }: { value: number | null | undefined; text: string; upIsGood?: boolean; suffix?: string }) {
  if (value === null || value === undefined || !Number.isFinite(value)) return null;
  // flat when the value rounds to zero at display precision (never show a red "−0.00x")
  const flat = Math.abs(value) < 1e-9 || !/[1-9]/.test(text);
  const good = flat ? null : (value > 0) === upIsGood;
  const Icon = flat ? Minus : value > 0 ? ArrowUpRight : ArrowDownRight;
  return (
    <span className={cx("inline-flex items-center gap-0.5 text-[12px] font-medium tnum", good === null ? "text-fg-3" : good ? "text-good-fg" : "text-bad-fg")}>
      <Icon className="size-3.5" strokeWidth={2.2} />
      {text}
      {suffix && <span className="ml-1 font-normal text-fg-3">{suffix}</span>}
    </span>
  );
}

/* ------------------------------------------------------------------------------------ states */
export function Skeleton({ className }: { className?: string }) {
  return <div className={cx("skeleton", className)} aria-hidden />;
}

export function PageSkeleton() {
  return (
    <div aria-busy="true" aria-label="Loading">
      <Skeleton className="mb-2 h-4 w-40" />
      <Skeleton className="mb-6 h-7 w-80" />
      <div className="mb-4 grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-6">
        {Array.from({ length: 6 }).map((_, i) => (
          <Skeleton key={i} className="h-[104px] rounded-xl" />
        ))}
      </div>
      <div className="grid gap-4 lg:grid-cols-2">
        <Skeleton className="h-64 rounded-xl" />
        <Skeleton className="h-64 rounded-xl" />
      </div>
    </div>
  );
}

export function TableSkeleton({ rows = 6 }: { rows?: number }) {
  return (
    <div className="space-y-2" aria-busy="true">
      {Array.from({ length: rows }).map((_, i) => (
        <Skeleton key={i} className="h-8" />
      ))}
    </div>
  );
}

export function EmptyState({ icon: Icon = Sparkles, title, body, action, className }: { icon?: LucideIcon; title: string; body?: ReactNode; action?: ReactNode; className?: string }) {
  return (
    <div className={cx("flex flex-col items-center justify-center px-6 py-10 text-center", className)}>
      <div className="mb-3 flex size-10 items-center justify-center rounded-full bg-subtle text-fg-3">
        <Icon className="size-5" strokeWidth={1.8} />
      </div>
      <div className="text-[13.5px] font-semibold text-fg">{title}</div>
      {body && <div className="mt-1 max-w-sm text-[12.5px] text-fg-2">{body}</div>}
      {action && <div className="mt-4">{action}</div>}
    </div>
  );
}

export function ErrorState({ error, onRetry, title = "We couldn't load this view" }: { error: unknown; onRetry?: () => void; title?: string }) {
  const msg = errorMessage(error);
  const forbidden = /403|not entitled|restricted|requires a GP role|not GP staff|not an LP/i.test(msg);
  return (
    <Card className="border-bad/30">
      <EmptyState
        icon={forbidden ? CircleAlert : AlertTriangle}
        title={forbidden ? "You don't have access to this view" : title}
        body={
          <>
            <span className="block">{msg}</span>
            <span className="mt-1 block text-fg-3">{forbidden ? "Switch persona or ask an administrator for the right role." : "Check that the API is running, then retry."}</span>
          </>
        }
        action={onRetry && !forbidden ? <Button icon={RefreshCw} onClick={onRetry}>Retry</Button> : undefined}
      />
    </Card>
  );
}

export function Spinner({ className }: { className?: string }) {
  return <Loader2 className={cx("size-4 animate-spin text-fg-3", className)} />;
}

/* ------------------------------------------------------------------------------------ tabs */
export function Tabs<T extends string>({ tabs, value, onChange, className }: { tabs: { id: T; label: ReactNode; count?: number }[]; value: T; onChange: (t: T) => void; className?: string }) {
  return (
    <div role="tablist" className={cx("flex items-center gap-1 overflow-x-auto border-b border-line", className)}>
      {tabs.map((t) => (
        <button
          key={t.id}
          role="tab"
          aria-selected={value === t.id}
          onClick={() => onChange(t.id)}
          className={cx(
            "relative -mb-px flex h-9 items-center gap-1.5 whitespace-nowrap px-3 text-[13px] font-medium transition-colors",
            value === t.id ? "text-fg after:absolute after:inset-x-2 after:bottom-0 after:h-0.5 after:rounded-full after:bg-accent" : "text-fg-3 hover:text-fg",
          )}
        >
          {t.label}
          {t.count !== undefined && <span className="rounded-full bg-subtle px-1.5 text-[11px] tnum text-fg-2">{t.count}</span>}
        </button>
      ))}
    </div>
  );
}

/** A tab / filter value stored in the URL query string (shareable deep links, back button restores state). */
export function useUrlState<T extends string>(key: string, fallback: T): [T, (v: T | null) => void] {
  const [sp, setSp] = useSearchParams();
  const v = (sp.get(key) as T | null) ?? fallback;
  const set = (nv: T | null) => {
    setSp(
      (prev) => {
        const n = new URLSearchParams(prev);
        if (nv === null || nv === fallback) n.delete(key);
        else n.set(key, nv);
        return n;
      },
      { replace: true },
    );
  };
  return [v, set];
}

export function Segmented<T extends string>({ options, value, onChange, size = "md" }: { options: { id: T; label: ReactNode }[]; value: T; onChange: (v: T) => void; size?: "sm" | "md" }) {
  return (
    <div className="inline-flex rounded-lg border border-line bg-subtle p-0.5" role="radiogroup">
      {options.map((o) => (
        <button
          key={o.id}
          role="radio"
          aria-checked={value === o.id}
          onClick={() => onChange(o.id)}
          className={cx(
            "rounded-md px-2.5 font-medium transition-colors",
            size === "sm" ? "h-6 text-[12px]" : "h-7 text-[12.5px]",
            value === o.id ? "bg-surface text-fg shadow-card" : "text-fg-3 hover:text-fg",
          )}
        >
          {o.label}
        </button>
      ))}
    </div>
  );
}

/* ------------------------------------------------------------------------------------ form */
const FIELD = "rounded-lg border border-line-strong bg-surface px-2.5 text-[13px] text-fg placeholder:text-fg-3 focus:border-accent focus:outline-none focus:ring-2 focus:ring-accent/25";

/** Fields are full-width unless the caller sets an explicit width (cx does not de-duplicate classes). */
const width = (c?: string) => (c && /(^|\s)(max-)?w-/.test(c) ? "" : "w-full");

export const Input = forwardRef<HTMLInputElement, InputHTMLAttributes<HTMLInputElement>>(function Input({ className, ...rest }, ref) {
  return <input ref={ref} className={cx(FIELD, width(className), "h-8", className)} {...rest} />;
});

export function Select({ className, children, ...rest }: SelectHTMLAttributes<HTMLSelectElement>) {
  return (
    <select className={cx(FIELD, width(className), "h-8 pr-7", className)} {...rest}>
      {children}
    </select>
  );
}

export function Textarea({ className, ...rest }: TextareaHTMLAttributes<HTMLTextAreaElement>) {
  return <textarea className={cx(FIELD, width(className), "min-h-24 py-2 leading-relaxed", className)} {...rest} />;
}

export function Field({ label, hint, children, error }: { label: string; hint?: ReactNode; children: ReactNode; error?: string | null }) {
  return (
    <label className="block">
      <span className="mb-1 block text-[12px] font-medium text-fg-2">{label}</span>
      {children}
      {hint && !error && <span className="mt-1 block text-[11.5px] text-fg-3">{hint}</span>}
      {error && <span className="mt-1 block text-[11.5px] text-bad-fg">{error}</span>}
    </label>
  );
}

export function Alert({ tone = "warn", title, children, icon }: { tone?: "warn" | "bad" | "good" | "info"; title?: ReactNode; children?: ReactNode; icon?: LucideIcon }) {
  const Icon = icon ?? (tone === "bad" ? CircleAlert : tone === "good" ? CheckCircle2 : tone === "info" ? Info : AlertTriangle);
  const t = { warn: "bg-warn-soft text-warn-fg", bad: "bg-bad-soft text-bad-fg", good: "bg-good-soft text-good-fg", info: "bg-info-soft text-fg-2" }[tone];
  return (
    <div role={tone === "bad" ? "alert" : "status"} className={cx("flex gap-2.5 rounded-lg px-3 py-2.5 text-[12.5px]", t)}>
      <Icon className="mt-0.5 size-4 shrink-0" strokeWidth={2} />
      <div className="min-w-0">
        {title && <div className="font-semibold">{title}</div>}
        {children && <div className={cx(title ? "mt-0.5" : "", "text-fg-2")}>{children}</div>}
      </div>
    </div>
  );
}

export function KeyValue({ items, cols = 2 }: { items: { k: ReactNode; v: ReactNode }[]; cols?: 1 | 2 | 3 }) {
  return (
    <dl className={cx("grid gap-x-6 gap-y-2.5", cols === 1 ? "grid-cols-1" : cols === 2 ? "grid-cols-2" : "grid-cols-3")}>
      {items.map((it, i) => (
        <div key={i} className="min-w-0">
          <dt className="text-[11.5px] text-fg-3">{it.k}</dt>
          <dd className="truncate text-[13px] font-medium text-fg tnum">{it.v}</dd>
        </div>
      ))}
    </dl>
  );
}

export function Avatar({ name, className }: { name: string; className?: string }) {
  const n = name.replace(/\(.*\)/, "").trim();
  const ini = n
    .split(/[\s.@_-]+/)
    .filter(Boolean)
    .slice(0, 2)
    .map((p) => p[0]?.toUpperCase())
    .join("");
  return <span className={cx("inline-flex size-6 shrink-0 items-center justify-center rounded-full bg-accent-soft text-[10.5px] font-semibold text-accent", className)}>{ini || "?"}</span>;
}

/**
 * A deliberate non-number: renders a short marker (e.g. "NM") with the reason a metric is not shown.
 * Integrity tests treat a missing value as acceptable only when it carries one of these.
 */
export function Reason({ children = "NM", why }: { children?: ReactNode; why: string }) {
  return (
    <span data-reason={why} title={why} className="cursor-help text-fg-3 decoration-dotted underline-offset-2 hover:underline">
      {children}
    </span>
  );
}
