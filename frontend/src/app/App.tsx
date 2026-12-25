import { useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import {
  BrowserRouter,
  NavLink,
  Navigate,
  Route,
  Routes,
} from "react-router-dom";
import { FilterPanel } from "../features/filters/FilterPanel";
import { EventList } from "../features/events/EventList";
import { NewsTicker } from "../features/events/NewsTicker";
import { KpiBar } from "../features/kpi/KpiBar";
import { MapView } from "../features/map/MapView";
import { Timeline } from "../features/timeline/Timeline";
import { AnalysisPage } from "../pages/AnalysisPage";
import { AssistantPage } from "../pages/AssistantPage";
import { GraphPage } from "../pages/GraphPage";
import { ReportsPage } from "../pages/ReportsPage";
import { NotificationBell } from "../features/notifications/NotificationBell";
import { CountryPage } from "../pages/CountryPage";
import { EventPage } from "../pages/EventPage";
import { RelationPage } from "../pages/RelationPage";
import { LoginPage } from "../pages/Login";
import { AccountPage } from "../pages/AccountPage";
import { DocumentsPage } from "../pages/DocumentsPage";
import { ImageGeoPage } from "../pages/ImageGeoPage";

// Temporarily hidden from the menu; the /image-geo route stays reachable by URL.
const SHOW_IMAGE_GEO_NAV = false;
import { QueuePage } from "../pages/QueuePage";
import { SafetyPage } from "../pages/SafetyPage";
import { UsersPage } from "../pages/UsersPage";
import { SourcesPage } from "../pages/Sources";
import { VerificationPage } from "../pages/Verification";
import { logout, onAuthLost, restoreSession } from "../shared/api";
import { useFilters } from "../shared/filters";
import { useCan, useMe, usePublicSettings } from "../shared/hooks";
import { setLanguage } from "../shared/i18n";
import { cx } from "../shared/ui";

function Dashboard() {
  const { t } = useTranslation();
  const demo = useFilters((s) => s.includeDemo);
  return (
    <div className="flex h-full min-h-0 flex-col gap-2 p-2">
      {demo && (
        <div className="rounded border border-fuchsia-700 bg-fuchsia-950/40 px-2 py-1 text-xs text-fuchsia-200">
          {t("common.demoWarning")}
        </div>
      )}
      <KpiBar />
      <NewsTicker />
      <div className="grid min-h-0 flex-1 grid-cols-[260px_1fr_380px] gap-2">
        <FilterPanel />
        <div className="grid min-h-0 grid-rows-[1fr_190px] gap-2">
          <MapView />
          <Timeline />
        </div>
        <EventList />
      </div>
    </div>
  );
}

function Shell({ onLogout }: { onLogout: () => void }) {
  const { t, i18n } = useTranslation();
  const mode = usePublicSettings();
  const me = useMe();
  const canSources = useCan("sources:read");
  const canAssistant = useCan("assistant:use");
  const canReports = useCan("reports:write");
  const canUpload = useCan("documents:upload");
  const canReview = useCan("events:review");
  const canUsers = useCan("users:admin");
  const canQueue = useCan("ai:admin");
  const link = ({ isActive }: { isActive: boolean }) =>
    cx(
      "rounded px-2 py-1",
      isActive
        ? "bg-slate-800 text-red-400"
        : "text-slate-300 hover:bg-slate-800/60 hover:text-red-400",
    );
  return (
    <div className="flex h-full flex-col">
      <nav className="flex items-center gap-3 border-b border-slate-800 bg-slate-950 px-3 py-2 text-sm">
        <span className="flex items-center gap-1.5 text-lg leading-none font-black tracking-[0.18em] text-red-400">
          <span aria-hidden className="h-5 w-1.5 rounded-sm bg-red-500" />
          {t("app.name")}
        </span>
        <NavLink to="/" end className={link}>
          {t("nav.dashboard")}
        </NavLink>
        <NavLink to="/analysis" className={link}>
          {t("nav.analysis")}
        </NavLink>
        <NavLink to="/graph" className={link}>
          {t("nav.graph")}
        </NavLink>
        {canAssistant && (
          <NavLink to="/assistant" className={link}>
            {t("nav.assistant")}
          </NavLink>
        )}
        {canReports && (
          <NavLink to="/reports" className={link}>
            {t("nav.reports")}
          </NavLink>
        )}
        {canUpload && (
          <NavLink to="/documents" className={link}>
            {t("nav.documents")}
          </NavLink>
        )}
        {SHOW_IMAGE_GEO_NAV && canReview && (
          <NavLink to="/image-geo" className={link}>
            {t("nav.imageGeo")}
          </NavLink>
        )}
        <NavLink to="/safety" className={link}>
          {t("nav.safety")}
        </NavLink>
        <NavLink to="/verification" className={link}>
          {t("nav.verification")}
        </NavLink>
        {canSources && (
          <NavLink to="/sources" className={link}>
            {t("nav.sources")}
          </NavLink>
        )}
        {canQueue && (
          <NavLink to="/queue" className={link}>
            {t("nav.queue")}
          </NavLink>
        )}
        {canUsers && (
          <NavLink to="/users" className={link}>
            {t("nav.users")}
          </NavLink>
        )}
        <div className="ml-auto flex items-center gap-2 text-xs">
          {mode.data?.mode === "offline" && (
            <span
              className="rounded border border-amber-700 px-1.5 py-0.5 text-amber-300"
              title={t("mode.offline_hint")}
            >
              {t("mode.offline")}
            </span>
          )}
          <NotificationBell />
          {(["tr", "en"] as const).map((l) => (
            <button
              key={l}
              className={cx(
                "btn-ghost uppercase text-red-400 hover:text-red-300",
                i18n.language === l && "bg-slate-800 font-semibold",
              )}
              onClick={() => setLanguage(l)}
            >
              {l}
            </button>
          ))}
          <NavLink to="/account" className="text-slate-500 hover:text-slate-300" title={t("account.title")}>
            {me.data?.email}
          </NavLink>
          <button className="btn-ghost" onClick={onLogout}>
            {t("nav.logout")}
          </button>
        </div>
      </nav>
      <main className="min-h-0 flex-1 overflow-auto">
        <Routes>
          <Route path="/" element={<Dashboard />} />
          <Route path="/events/:id" element={<EventPage />} />
          <Route path="/analysis" element={<AnalysisPage />} />
          <Route path="/graph" element={<GraphPage />} />
          <Route path="/assistant" element={<AssistantPage />} />
          <Route path="/reports" element={<ReportsPage />} />
          <Route path="/countries/:iso2" element={<CountryPage />} />
          <Route path="/relations/:a/:b" element={<RelationPage />} />
          <Route path="/verification" element={<VerificationPage />} />
          <Route path="/sources" element={<SourcesPage />} />
          <Route path="/documents" element={<DocumentsPage />} />
          <Route path="/image-geo" element={<ImageGeoPage />} />
          <Route path="/queue" element={<QueuePage />} />
          <Route path="/safety" element={<SafetyPage />} />
          <Route path="/users" element={<UsersPage />} />
          <Route path="/account" element={<AccountPage onPasswordChanged={onLogout} />} />
          <Route path="*" element={<Navigate to="/" replace />} />
        </Routes>
      </main>
    </div>
  );
}

export function App() {
  const qc = useQueryClient();
  const [authed, setAuthed] = useState<boolean | null>(null); // null = restoring session
  const me = useMe(authed === true);

  useEffect(() => {
    void restoreSession().then(setAuthed);
    return onAuthLost(() => setAuthed(false));
  }, []);
  useEffect(() => {
    if (me.isError) setAuthed(false);
  }, [me.isError]);

  if (authed === null) return null;
  if (!authed) return <LoginPage onDone={() => setAuthed(true)} />;
  return (
    <BrowserRouter>
      <Shell
        onLogout={async () => {
          await logout().catch(() => undefined);
          qc.clear();
          setAuthed(false);
        }}
      />
    </BrowserRouter>
  );
}
