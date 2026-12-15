import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import { useQuery, type UseQueryOptions } from "@tanstack/react-query";
import { useLocation, useNavigate } from "react-router-dom";
import { apiGet, setIdentity } from "@/lib/api";
import { SNAPSHOT } from "@/lib/snapshot";
import type { Session } from "@/lib/types";

export const DEFAULT_LP = "cio@northbridge-pension.example";
export const DEFAULT_GP = "maria.chen@halcyon-crest.example";
export type Side = "lp" | "gp";

interface SessionCtx {
  persona: string;
  investor: string | null;
  side: Side;
  session: Session | undefined;
  sessionError: unknown;
  isLocal: boolean;
  setPersona: (email: string) => void;
  setInvestor: (id: string | null) => void;
  theme: "light" | "dark";
  toggleTheme: () => void;
}

const Ctx = createContext<SessionCtx | null>(null);

/** Query parameters (?as=, ?inv=); in the snapshot build they sit inside the #hash route. */
function urlParams(): URLSearchParams {
  return new URLSearchParams(SNAPSHOT ? (window.location.hash.split("?")[1] ?? "") : window.location.search);
}

function initialPersona(path: string): string {
  const url = urlParams().get("as");
  if (url) return url;
  const saved = localStorage.getItem("pm.persona");
  if (saved) {
    // keep the saved persona only if it matches the side the URL asks for
    const savedIsGp = (saved.endsWith("@halcyon-crest.example") && !saved.startsWith("ir.preview")) || saved === "outsider@example.com";
    const onGp = path.startsWith("/gp");
    const onLp = path.startsWith("/lp");
    if ((!onGp && !onLp) || onGp === savedIsGp) return saved;
  }
  return path.startsWith("/gp") ? DEFAULT_GP : DEFAULT_LP;
}

export function SessionProvider({ children }: { children: ReactNode }) {
  const location = useLocation();
  const navigate = useNavigate();
  const [persona, setPersonaState] = useState<string>(() => initialPersona(location.pathname));
  const [investor, setInvestorState] = useState<string | null>(() => urlParams().get("inv") || localStorage.getItem(`pm.inv.${initialPersona(location.pathname)}`));
  const [theme, setTheme] = useState<"light" | "dark">(() => (document.documentElement.classList.contains("dark") ? "dark" : "light"));

  // identity must be set synchronously before the first query fires
  setIdentity({ persona, investor });

  const sessionQ = useQuery({ queryKey: ["session", persona], queryFn: ({ signal }) => apiGet<Session>("/api/session", signal), staleTime: 60_000 });
  const session = sessionQ.data;
  const isLocal = session ? session.mode === "local" : true;

  const side: Side = useMemo(() => {
    if (location.pathname.startsWith("/gp")) return "gp";
    if (location.pathname.startsWith("/lp")) return "lp";
    if (session?.personas?.gp.some((p) => p.email === persona)) return "gp";
    if (session?.experience === "gp") return "gp";
    return "lp";
  }, [location.pathname, session, persona]);

  const setPersona = useCallback(
    (email: string) => {
      localStorage.setItem("pm.persona", email);
      const inv = localStorage.getItem(`pm.inv.${email}`);
      setIdentity({ persona: email, investor: inv });
      setPersonaState(email);
      setInvestorState(inv);
      const toGp = !!session?.personas?.gp.some((p) => p.email === email);
      navigate(toGp ? "/gp/briefing" : "/lp/briefing");
    },
    [navigate, session],
  );

  const setInvestor = useCallback(
    (id: string | null) => {
      if (id) localStorage.setItem(`pm.inv.${persona}`, id);
      else localStorage.removeItem(`pm.inv.${persona}`);
      setIdentity({ investor: id });
      setInvestorState(id);
      const sp = urlParams();
      if (id) sp.set("inv", id);
      else sp.delete("inv");
      navigate({ pathname: location.pathname, search: sp.toString() ? `?${sp}` : "" }, { replace: true });
    },
    [persona, navigate, location.pathname],
  );

  // a GP persona landing on an LP url (or vice versa) — switch to a sensible persona for that side (local demo only)
  useEffect(() => {
    if (!session?.personas) return;
    const isGp = session.personas.gp.some((p) => p.email === persona);
    if (location.pathname.startsWith("/gp") && !isGp) {
      setIdentity({ persona: DEFAULT_GP, investor: null });
      setPersonaState(DEFAULT_GP);
      setInvestorState(null);
    } else if (location.pathname.startsWith("/lp") && isGp) {
      setIdentity({ persona: DEFAULT_LP, investor: null });
      setPersonaState(DEFAULT_LP);
      setInvestorState(null);
    }
  }, [location.pathname, session, persona]);

  useEffect(() => {
    localStorage.setItem("pm.persona", persona);
  }, [persona]);

  const toggleTheme = useCallback(() => {
    setTheme((t) => {
      const n = t === "dark" ? "light" : "dark";
      document.documentElement.classList.toggle("dark", n === "dark");
      localStorage.setItem("pm.theme", n);
      return n;
    });
  }, []);

  const value = useMemo<SessionCtx>(
    () => ({ persona, investor, side, session, sessionError: sessionQ.error, isLocal, setPersona, setInvestor, theme, toggleTheme }),
    [persona, investor, side, session, sessionQ.error, isLocal, setPersona, setInvestor, theme, toggleTheme],
  );
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}

export function useSession(): SessionCtx {
  const c = useContext(Ctx);
  if (!c) throw new Error("useSession outside SessionProvider");
  return c;
}

/** GET with a cache key scoped to persona (and investor for LP endpoints). */
export function useApi<T>(path: string | null, opts?: Partial<UseQueryOptions<T>>) {
  const { persona, investor } = useSession();
  const scope = path?.startsWith("/api/lp") ? investor ?? "default" : "-";
  return useQuery<T>({
    queryKey: ["api", persona, scope, path],
    queryFn: ({ signal }) => apiGet<T>(path as string, signal),
    enabled: !!path,
    staleTime: 60_000,
    ...opts,
  });
}

export function apiKey(persona: string, investor: string | null, path: string) {
  return ["api", persona, path.startsWith("/api/lp") ? investor ?? "default" : "-", path];
}
