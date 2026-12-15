import { lazy, StrictMode, Suspense, type ReactNode } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter, HashRouter, Navigate, Route, Routes } from "react-router-dom";
import { SNAPSHOT, ensureStorage } from "./lib/snapshot";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import "./index.css";
import { SessionProvider, useSession } from "./app/session";
import { UiStateProvider } from "./app/ui-state";
import { ToastProvider } from "./components/toast";
import { ExplainProvider } from "./components/ExplainDrawer";
import { PageSkeleton } from "./components/ui";
import { ApiError } from "./lib/api";
import { Layout } from "./shell/Layout";

const LpBriefing = lazy(() => import("./pages/lp/Briefing"));
const LpPortfolio = lazy(() => import("./pages/lp/Portfolio"));
const LpFund = lazy(() => import("./pages/lp/Fund"));
const LpCash = lazy(() => import("./pages/lp/Cash"));
const LpExposure = lazy(() => import("./pages/lp/Exposure"));
const LpDocuments = lazy(() => import("./pages/lp/Documents"));
const LpRequests = lazy(() => import("./pages/lp/Requests"));
const GpBriefing = lazy(() => import("./pages/gp/Briefing"));
const GpFunds = lazy(() => import("./pages/gp/Funds"));
const GpFund = lazy(() => import("./pages/gp/Fund"));
const GpCredit = lazy(() => import("./pages/gp/Credit"));
const GpLoan = lazy(() => import("./pages/gp/Loan"));
const GpInvestors = lazy(() => import("./pages/gp/Investors"));
const GpInvestor = lazy(() => import("./pages/gp/Investor"));
const GpOperations = lazy(() => import("./pages/gp/Operations"));
const GpDataQuality = lazy(() => import("./pages/gp/DataQuality"));
const GpPlatform = lazy(() => import("./pages/gp/Platform"));
const Metrics = lazy(() => import("./pages/Metrics"));
const SearchPage = lazy(() => import("./pages/Search"));
const GraphEntity = lazy(() => import("./pages/GraphEntity"));
const NotFound = lazy(() => import("./pages/NotFound"));

if (SNAPSHOT) ensureStorage();
const Router = SNAPSHOT ? HashRouter : BrowserRouter;

const qc = new QueryClient({
  defaultOptions: {
    queries: {
      retry: (n, e) => !(e instanceof ApiError && e.status >= 400 && e.status < 500) && n < 2,
      refetchOnWindowFocus: false,
    },
  },
});

function Home() {
  const { side } = useSession();
  return <Navigate to={side === "gp" ? "/gp/briefing" : "/lp/briefing"} replace />;
}

const S = ({ children }: { children: ReactNode }) => <Suspense fallback={<PageSkeleton />}>{children}</Suspense>;

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <QueryClientProvider client={qc}>
      <Router>
        <SessionProvider>
          <UiStateProvider>
            <ToastProvider>
              <ExplainProvider>
              <Routes>
                <Route element={<Layout />}>
                  <Route index element={<Home />} />
                  <Route path="lp" element={<Navigate to="/lp/briefing" replace />} />
                  <Route path="lp/briefing" element={<S><LpBriefing /></S>} />
                  <Route path="lp/portfolio" element={<S><LpPortfolio /></S>} />
                  <Route path="lp/funds/:fundId" element={<S><LpFund /></S>} />
                  <Route path="lp/cash" element={<S><LpCash /></S>} />
                  <Route path="lp/exposure" element={<S><LpExposure /></S>} />
                  <Route path="lp/documents" element={<S><LpDocuments /></S>} />
                  <Route path="lp/requests" element={<S><LpRequests /></S>} />
                  <Route path="lp/graph/:nodeId" element={<S><GraphEntity /></S>} />
                  <Route path="lp/metrics" element={<S><Metrics /></S>} />
                  <Route path="lp/search" element={<S><SearchPage /></S>} />
                  <Route path="gp" element={<Navigate to="/gp/briefing" replace />} />
                  <Route path="gp/briefing" element={<S><GpBriefing /></S>} />
                  <Route path="gp/funds" element={<S><GpFunds /></S>} />
                  <Route path="gp/funds/:fundId" element={<S><GpFund /></S>} />
                  <Route path="gp/credit" element={<S><GpCredit /></S>} />
                  <Route path="gp/credit/loans/:loanId" element={<S><GpLoan /></S>} />
                  <Route path="gp/investors" element={<S><GpInvestors /></S>} />
                  <Route path="gp/investors/:investorId" element={<S><GpInvestor /></S>} />
                  <Route path="gp/operations" element={<S><GpOperations /></S>} />
                  <Route path="gp/data-quality" element={<S><GpDataQuality /></S>} />
                  <Route path="gp/platform" element={<S><GpPlatform /></S>} />
                  <Route path="gp/graph/:nodeId" element={<S><GraphEntity /></S>} />
                  <Route path="gp/metrics" element={<S><Metrics /></S>} />
                  <Route path="gp/search" element={<S><SearchPage /></S>} />
                  <Route path="*" element={<S><NotFound /></S>} />
                </Route>
              </Routes>
              </ExplainProvider>
            </ToastProvider>
          </UiStateProvider>
        </SessionProvider>
      </Router>
    </QueryClientProvider>
  </StrictMode>,
);
