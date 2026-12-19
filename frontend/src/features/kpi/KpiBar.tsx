import { useTranslation } from "react-i18next";
import { useKpi } from "../../shared/hooks";

const ITEMS: [string, string, string][] = [
  ["events", "kpi.events", "text-slate-100"],
  ["reports", "kpi.reports", "text-slate-300"],
  ["countries", "kpi.countries", "text-slate-300"],
  ["multi_source_events", "kpi.multi", "text-emerald-300"],
  ["disputed", "kpi.disputed", "text-rose-300"],
  ["with_contradictions", "kpi.contradictions", "text-rose-300"],
  ["pending_review", "kpi.pending", "text-amber-300"],
];

export function KpiBar() {
  const { t, i18n } = useTranslation();
  const { data } = useKpi();
  return (
    <div className="grid grid-cols-4 gap-2 lg:grid-cols-7">
      {ITEMS.map(([key, label, color]) => (
        <div key={key} className="rounded-lg border border-slate-800 bg-slate-900/70 px-3 py-2">
          <div className={`text-lg font-semibold tabular-nums ${color}`}>
            {data ? (data[key] ?? 0).toLocaleString(i18n.language) : "–"}
          </div>
          <div className="text-[11px] text-slate-500">{t(label)}</div>
        </div>
      ))}
    </div>
  );
}
