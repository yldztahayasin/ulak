import { CalendarClock, Download, FileText, Trash2 } from "lucide-react";
import { useState } from "react";
import { useTranslation } from "react-i18next";
import { useSearchParams } from "react-router-dom";
import { download } from "../shared/api";
import { toParams } from "../shared/filters";
import { useApiMutation, useCountries, useCurrentFilters, useReports, useSchedules } from "../shared/hooks";
import { useLocalized } from "../shared/i18n";
import type { ReportBrief } from "../shared/types";
import { Badge, ErrorBox, Loading, Panel, cx } from "../shared/ui";

const TYPES = ["daily", "weekly", "monthly", "country", "custom"] as const;

function ReportRow({ r, highlight }: { r: ReportBrief; highlight: boolean }) {
  const { t, i18n } = useTranslation();
  const [busy, setBusy] = useState<string | null>(null);
  const [err, setErr] = useState<unknown>(null);
  const get = async (fmt: string) => {
    setBusy(fmt);
    setErr(null);
    try {
      await download(`/reports/${r.id}/download`, { format: fmt, lang: i18n.language === "en" ? "en" : "tr" });
    } catch (e) {
      setErr(e);
    } finally {
      setBusy(null);
    }
  };
  return (
    <div className={cx("border-b border-slate-800 px-3 py-2.5", highlight && "bg-sky-950/40")}>
      <div className="flex flex-wrap items-center gap-2 text-sm">
        <FileText size={14} className="text-slate-500" />
        <span className="text-slate-100">{r.title}</span>
        {r.includes_demo && <Badge className="bg-fuchsia-600 text-white">{t("common.demo")}</Badge>}
        {r.status !== "done" && <Badge className="bg-rose-600/20 text-rose-300">{r.error ?? r.status}</Badge>}
      </div>
      <div className="mt-1 flex flex-wrap items-center gap-2 text-[11px] text-slate-500">
        <span>{t(`reports.type.${r.report_type}`)}</span>
        <span>· {t("reports.events", { count: r.events_total ?? 0 })}</span>
        <span>· {t("reports.asOf")}: {new Date(r.data_as_of ?? r.created_at).toLocaleString(i18n.language === "en" ? "en-GB" : "tr-TR")}</span>
        <span className="ml-auto flex flex-wrap gap-1">
          {r.formats.map((f) => (
            <button key={f} className="btn-ghost flex items-center gap-0.5 px-1.5 py-0.5 text-[11px] uppercase" disabled={!!busy} onClick={() => get(f)}>
              <Download size={10} /> {busy === f ? "…" : f}
            </button>
          ))}
        </span>
      </div>
      {err != null && <ErrorBox error={err} />}
    </div>
  );
}

export function ReportsPage() {
  const { t, i18n } = useTranslation();
  const loc = useLocalized();
  const [params] = useSearchParams();
  const open = params.get("open");
  const list = useReports();
  const schedules = useSchedules();
  const countries = useCountries();
  const dashboard = useCurrentFilters();
  const [type, setType] = useState<(typeof TYPES)[number]>("weekly");
  const [country, setCountry] = useState("");
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const [useDash, setUseDash] = useState(false);
  const [schedName, setSchedName] = useState("");
  const [freq, setFreq] = useState("weekly");
  const create = useApiMutation<Record<string, unknown>>(() => "/reports", "POST", [["reports"]]);
  const createSched = useApiMutation<Record<string, unknown>>(() => "/report-schedules", "POST", [["schedules"]]);
  const patchSched = useApiMutation<{ id: string; is_active: boolean }>((b) => `/report-schedules/${b.id}`, "PATCH", [["schedules"]]);
  const delSched = useApiMutation<{ id: string }>((b) => `/report-schedules/${b.id}`, "DELETE", [["schedules"]]);

  const parameters = (withDates: boolean) => {
    const p: Record<string, unknown> = { language: i18n.language === "en" ? "en" : "tr" };
    if (useDash) {
      const d = toParams(dashboard);
      Object.assign(p, { category_id: d.category_id, country: d.country, verification_status: d.verification_status });
    }
    if (type === "country" && country) p.country = [country];
    if (withDates && type === "custom") Object.assign(p, { date_from: from || null, date_to: to || null });
    return p;
  };
  const needCountry = type === "country" && !country;

  return (
    <div className="mx-auto max-w-6xl space-y-3 p-4">
      <h1 className="text-xl font-semibold text-slate-100">{t("reports.title")}</h1>
      <Panel title={t("reports.new")}>
        <div className="grid gap-3 p-3 md:grid-cols-2">
          <div className="space-y-2">
            <label className="block text-xs text-slate-400">
              {t("reports.typeLabel")}
              <select className="input mt-1 w-full" value={type} onChange={(e) => setType(e.target.value as typeof type)}>
                {TYPES.map((x) => (
                  <option key={x} value={x}>
                    {t(`reports.type.${x}`)} — {t(`reports.typeHint.${x}`)}
                  </option>
                ))}
              </select>
            </label>
            {type === "country" && (
              <select className="input w-full" value={country} onChange={(e) => setCountry(e.target.value)}>
                <option value="">{t("reports.pickCountry")}</option>
                {(countries.data ?? []).map((c) => (
                  <option key={c.iso2} value={c.iso2}>
                    {loc.name(c)}
                  </option>
                ))}
              </select>
            )}
            {type === "custom" && (
              <div className="flex gap-2">
                <input type="date" className="input flex-1" value={from} onChange={(e) => setFrom(e.target.value)} aria-label={t("filters.dateFrom")} />
                <input type="date" className="input flex-1" value={to} onChange={(e) => setTo(e.target.value)} aria-label={t("filters.dateTo")} />
              </div>
            )}
          </div>
          <div className="space-y-2 text-xs text-slate-400">
            <label className="flex items-center gap-1.5">
              <input type="checkbox" checked={useDash} onChange={(e) => setUseDash(e.target.checked)} /> {t("reports.useDashboard")}
            </label>
            <p className="text-[11px] text-slate-500">{t("reports.note")}</p>
            <button
              className="btn-ghost text-sky-300"
              disabled={needCountry || create.isPending}
              onClick={() => create.mutate({ report_type: type, parameters: parameters(true) })}
            >
              {create.isPending ? t("common.loading") : t("reports.generate")}
            </button>
            {create.error && <ErrorBox error={create.error} />}
          </div>
        </div>
        {type !== "custom" && (
          <div className="flex flex-wrap items-center gap-2 border-t border-slate-800 px-3 py-2 text-xs text-slate-400">
            <CalendarClock size={13} />
            <input className="input w-56 py-1 text-xs" placeholder={t("reports.scheduleName")} value={schedName} onChange={(e) => setSchedName(e.target.value)} />
            <select className="input w-40 py-1 text-xs" value={freq} onChange={(e) => setFreq(e.target.value)}>
              {["daily", "weekly", "monthly"].map((f) => (
                <option key={f} value={f}>
                  {t(`reports.freq.${f}`)}
                </option>
              ))}
            </select>
            <button
              className="btn-ghost text-sky-300"
              disabled={!schedName.trim() || needCountry || createSched.isPending}
              onClick={() =>
                createSched.mutate(
                  { name: schedName, report_type: type, frequency: freq, parameters: parameters(false) },
                  { onSuccess: () => setSchedName("") },
                )
              }
            >
              {t("reports.schedule")}
            </button>
            <span className="text-[11px] text-slate-500">{t("reports.scheduleNote")}</span>
            {createSched.error && <ErrorBox error={createSched.error} />}
          </div>
        )}
      </Panel>

      <Panel title={t("reports.schedules")}>
        {schedules.isLoading && <Loading />}
        {(schedules.data ?? []).length === 0 && !schedules.isLoading && <div className="p-3 text-sm text-slate-500">{t("reports.noSchedules")}</div>}
        {(schedules.data ?? []).map((s) => (
          <div key={s.id} className="flex flex-wrap items-center gap-2 border-b border-slate-800 px-3 py-2 text-xs">
            <span className="text-sm text-slate-100">{s.name}</span>
            <span className="text-slate-500">
              {t(`reports.type.${s.report_type}`)} · {t(`reports.freq.${s.frequency}`)} · {t("reports.nextRun")}:{" "}
              {s.is_active ? new Date(s.next_run_at).toLocaleString(i18n.language === "en" ? "en-GB" : "tr-TR") : "—"}
            </span>
            <label className="ml-auto flex items-center gap-1 text-slate-400">
              <input type="checkbox" checked={s.is_active} onChange={(e) => patchSched.mutate({ id: s.id, is_active: e.target.checked })} /> {t("reports.active")}
            </label>
            <button className="btn-ghost text-rose-300" title={t("reports.deleteSchedule")} aria-label={t("reports.deleteSchedule")} onClick={() => delSched.mutate({ id: s.id })}>
              <Trash2 size={13} />
            </button>
          </div>
        ))}
        <p className="px-3 py-2 text-[11px] text-slate-500">{t("reports.deleteNote")}</p>
      </Panel>

      <Panel title={t("reports.list")}>
        {list.isLoading && <Loading />}
        {list.error && <ErrorBox error={list.error} />}
        {(list.data ?? []).map((r) => (
          <ReportRow key={r.id} r={r} highlight={r.id === open} />
        ))}
        {list.data?.length === 0 && <div className="p-3 text-sm text-slate-500">{t("reports.none")}</div>}
      </Panel>
    </div>
  );
}
