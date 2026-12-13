import { createContext, useCallback, useContext, useState, type ReactNode } from "react";
import { createPortal } from "react-dom";
import { CheckCircle2, CircleAlert, Info, X } from "lucide-react";
import { cx } from "./ui";

type Tone = "success" | "error" | "info";
interface Toast {
  id: number;
  tone: Tone;
  title: string;
  body?: string;
}

const Ctx = createContext<(t: Omit<Toast, "id">) => void>(() => {});
let seq = 0;

export function ToastProvider({ children }: { children: ReactNode }) {
  const [items, setItems] = useState<Toast[]>([]);
  const push = useCallback((t: Omit<Toast, "id">) => {
    const id = ++seq;
    setItems((s) => [...s.slice(-3), { ...t, id }]);
    setTimeout(() => setItems((s) => s.filter((x) => x.id !== id)), t.tone === "error" ? 8000 : 4500);
  }, []);
  return (
    <Ctx.Provider value={push}>
      {children}
      {createPortal(
        <div className="pointer-events-none fixed right-4 bottom-4 z-[70] flex w-[360px] max-w-[calc(100vw-2rem)] flex-col gap-2" aria-live="polite">
          {items.map((t) => {
            const Icon = t.tone === "success" ? CheckCircle2 : t.tone === "error" ? CircleAlert : Info;
            return (
              <div key={t.id} role={t.tone === "error" ? "alert" : "status"} data-testid="toast" className="anim-pop pointer-events-auto flex gap-3 rounded-xl border border-line bg-surface p-3 shadow-pop">
                <Icon className={cx("mt-0.5 size-4 shrink-0", t.tone === "success" ? "text-good-fg" : t.tone === "error" ? "text-bad-fg" : "text-accent")} />
                <div className="min-w-0 flex-1">
                  <div className="text-[13px] font-semibold text-fg">{t.title}</div>
                  {t.body && <div className="mt-0.5 text-[12.5px] text-fg-2">{t.body}</div>}
                </div>
                <button aria-label="Dismiss" className="text-fg-3 hover:text-fg" onClick={() => setItems((s) => s.filter((x) => x.id !== t.id))}>
                  <X className="size-3.5" />
                </button>
              </div>
            );
          })}
        </div>,
        document.body,
      )}
    </Ctx.Provider>
  );
}

export function useToast() {
  return useContext(Ctx);
}
