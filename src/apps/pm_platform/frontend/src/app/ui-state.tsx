import { createContext, useCallback, useContext, useMemo, useState, type ReactNode } from "react";

interface UiState {
  askOpen: boolean;
  askSeed: { q: string; n: number } | null;
  openAsk: (question?: string) => void;
  closeAsk: () => void;
  paletteOpen: boolean;
  setPaletteOpen: (v: boolean) => void;
  helpOpen: boolean;
  setHelpOpen: (v: boolean) => void;
  navCollapsed: boolean;
  toggleNav: () => void;
}

const Ctx = createContext<UiState | null>(null);

export function UiStateProvider({ children }: { children: ReactNode }) {
  const [askOpen, setAskOpen] = useState(false);
  const [askSeed, setAskSeed] = useState<{ q: string; n: number } | null>(null);
  const [paletteOpen, setPaletteOpen] = useState(false);
  const [helpOpen, setHelpOpen] = useState(false);
  const [navCollapsed, setNavCollapsed] = useState(() => localStorage.getItem("pm.nav") === "collapsed");

  const openAsk = useCallback((question?: string) => {
    setAskOpen(true);
    if (question) setAskSeed((s) => ({ q: question, n: (s?.n ?? 0) + 1 }));
  }, []);
  const closeAsk = useCallback(() => setAskOpen(false), []);
  const toggleNav = useCallback(() => {
    setNavCollapsed((c) => {
      localStorage.setItem("pm.nav", c ? "open" : "collapsed");
      return !c;
    });
  }, []);

  const v = useMemo(
    () => ({ askOpen, askSeed, openAsk, closeAsk, paletteOpen, setPaletteOpen, helpOpen, setHelpOpen, navCollapsed, toggleNav }),
    [askOpen, askSeed, openAsk, closeAsk, paletteOpen, helpOpen, navCollapsed, toggleNav],
  );
  return <Ctx.Provider value={v}>{children}</Ctx.Provider>;
}

export function useUi(): UiState {
  const c = useContext(Ctx);
  if (!c) throw new Error("useUi outside provider");
  return c;
}
