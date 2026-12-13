import { useEffect, useLayoutEffect, useRef, useState, type ReactNode, type RefObject } from "react";
import { createPortal } from "react-dom";
import { X } from "lucide-react";
import { cx, IconButton } from "./ui";

/** Stack of open modal layers: Esc and the focus trap only act on the topmost one. */
const layers: symbol[] = [];

function useEscape(open: boolean, onClose: () => void) {
  useEffect(() => {
    if (!open) return;
    const me = Symbol("layer");
    layers.push(me);
    const h = (e: KeyboardEvent) => {
      if (e.key === "Escape" && layers[layers.length - 1] === me) {
        e.stopPropagation();
        onClose();
      }
    };
    window.addEventListener("keydown", h);
    return () => {
      window.removeEventListener("keydown", h);
      layers.splice(layers.indexOf(me), 1);
    };
  }, [open, onClose]);
}

const FOCUSABLE = 'a[href],button:not([disabled]),input:not([disabled]),select:not([disabled]),textarea:not([disabled]),[tabindex]:not([tabindex="-1"]),summary';

/** Keep keyboard focus inside a modal layer; restore it to the opener on close. */
function useFocusTrap(open: boolean, ref: RefObject<HTMLElement | null>) {
  useEffect(() => {
    if (!open) return;
    const opener = document.activeElement as HTMLElement | null;
    const el = ref.current;
    const items = () => (el ? [...el.querySelectorAll<HTMLElement>(FOCUSABLE)].filter((x) => x.offsetParent !== null) : []);
    const t = window.setTimeout(() => {
      if (el && !el.contains(document.activeElement)) (el.querySelector<HTMLElement>("[data-autofocus]") ?? items()[0] ?? el).focus();
    }, 0);
    const h = (e: KeyboardEvent) => {
      if (e.key !== "Tab" || !el) return;
      const f = items();
      if (!f.length) return;
      const first = f[0];
      const last = f[f.length - 1];
      if (e.shiftKey && (document.activeElement === first || !el.contains(document.activeElement))) {
        e.preventDefault();
        last.focus();
      } else if (!e.shiftKey && (document.activeElement === last || !el.contains(document.activeElement))) {
        e.preventDefault();
        first.focus();
      }
    };
    document.addEventListener("keydown", h);
    return () => {
      window.clearTimeout(t);
      document.removeEventListener("keydown", h);
      if (opener && document.contains(opener)) opener.focus();
    };
  }, [open, ref]);
}

/** Side drawer: details without leaving the page (progressive disclosure). */
export function Drawer({ open, onClose, title, sub, children, footer, width = 560, actions, testId, z = 40 }: { open: boolean; onClose: () => void; title: ReactNode; sub?: ReactNode; children: ReactNode; footer?: ReactNode; width?: number; actions?: ReactNode; testId?: string; z?: number }) {
  useEscape(open, onClose);
  const ref = useRef<HTMLDivElement>(null);
  useFocusTrap(open, ref);
  if (!open) return null;
  return createPortal(
    <div ref={ref} tabIndex={-1} className="fixed inset-0 outline-none" style={{ zIndex: z }} role="dialog" aria-modal="true" aria-label={typeof title === "string" ? title : "Details"} data-testid={testId}>
      <div className="absolute inset-0 bg-[var(--overlay)] anim-fade" onClick={onClose} />
      <aside className="anim-slide absolute inset-y-0 right-0 flex max-w-full flex-col border-l border-line bg-surface shadow-modal" style={{ width }}>
        <header className="flex items-start justify-between gap-3 border-b border-line px-5 py-4">
          <div className="min-w-0">
            <h2 className="truncate text-[15px] font-semibold tracking-tight text-fg">{title}</h2>
            {sub && <div className="mt-0.5 text-[12.5px] text-fg-3">{sub}</div>}
          </div>
          <div className="flex items-center gap-1">
            {actions}
            <IconButton icon={X} label="Close (Esc)" onClick={onClose} />
          </div>
        </header>
        <div className="min-h-0 flex-1 overflow-y-auto px-5 py-4">{children}</div>
        {footer && <footer className="border-t border-line px-5 py-3">{footer}</footer>}
      </aside>
    </div>,
    document.body,
  );
}

export function Dialog({ open, onClose, title, sub, children, footer, width = 520 }: { open: boolean; onClose: () => void; title: ReactNode; sub?: ReactNode; children: ReactNode; footer?: ReactNode; width?: number }) {
  useEscape(open, onClose);
  const ref = useRef<HTMLDivElement>(null);
  useFocusTrap(open, ref);
  if (!open) return null;
  return createPortal(
    <div ref={ref} tabIndex={-1} className="fixed inset-0 z-50 flex items-start outline-none justify-center overflow-y-auto p-4 pt-[10vh]" role="dialog" aria-modal="true" aria-label={typeof title === "string" ? title : "Dialog"}>
      <div className="fixed inset-0 bg-[var(--overlay)] anim-fade" onClick={onClose} />
      <div className="anim-pop relative w-full rounded-2xl border border-line bg-surface shadow-modal" style={{ maxWidth: width }}>
        <header className="flex items-start justify-between gap-3 px-5 pt-4 pb-2">
          <div>
            <h2 className="text-[15px] font-semibold tracking-tight text-fg">{title}</h2>
            {sub && <div className="mt-0.5 text-[12.5px] text-fg-3">{sub}</div>}
          </div>
          <IconButton icon={X} label="Close (Esc)" onClick={onClose} />
        </header>
        <div className="px-5 pb-4">{children}</div>
        {footer && <footer className="flex items-center justify-end gap-2 rounded-b-2xl border-t border-line bg-subtle px-5 py-3">{footer}</footer>}
      </div>
    </div>,
    document.body,
  );
}

/** Anchored floating panel (portal), flips above when there is no room below. */
export function Floating({ anchor, open, onClose, children, align = "start", className, interactive = true }: { anchor: RefObject<HTMLElement | null>; open: boolean; onClose: () => void; children: ReactNode; align?: "start" | "end"; className?: string; interactive?: boolean }) {
  const ref = useRef<HTMLDivElement>(null);
  const [pos, setPos] = useState<{ top: number; left: number } | null>(null);
  useEscape(open, onClose);

  useLayoutEffect(() => {
    if (!open || !anchor.current) return;
    const place = () => {
      const a = anchor.current!.getBoundingClientRect();
      const el = ref.current;
      const w = el?.offsetWidth ?? 300;
      const h = el?.offsetHeight ?? 200;
      let left = align === "end" ? a.right - w : a.left;
      left = Math.max(8, Math.min(left, window.innerWidth - w - 8));
      let top = a.bottom + 6;
      if (top + h > window.innerHeight - 8 && a.top - h - 6 > 8) top = a.top - h - 6;
      setPos({ top, left });
    };
    place();
    const id = requestAnimationFrame(place);
    window.addEventListener("scroll", place, true);
    window.addEventListener("resize", place);
    return () => {
      cancelAnimationFrame(id);
      window.removeEventListener("scroll", place, true);
      window.removeEventListener("resize", place);
    };
  }, [open, anchor, align]);

  useEffect(() => {
    if (!open || !interactive) return;
    const h = (e: MouseEvent) => {
      const t = e.target as Node;
      if (ref.current?.contains(t) || anchor.current?.contains(t)) return;
      onClose();
    };
    document.addEventListener("mousedown", h);
    return () => document.removeEventListener("mousedown", h);
  }, [open, onClose, anchor, interactive]);

  if (!open) return null;
  return createPortal(
    <div
      ref={ref}
      className={cx("anim-pop fixed z-[60] rounded-xl border border-line bg-surface shadow-pop", className)}
      style={{ top: pos?.top ?? -9999, left: pos?.left ?? -9999 }}
    >
      {children}
    </div>,
    document.body,
  );
}
