import { ExternalLink, Info } from "lucide-react";
import type { ReactNode } from "react";
import { useTranslation } from "react-i18next";
import { useFilters } from "../../shared/filters";
import { useCurrentFilters } from "../../shared/hooks";
import type { IndicatorValue, Provenance } from "../../shared/types";
import { cx } from "../../shared/ui";
import { safeHref } from "../../shared/url";

/** Shown under every statistic: where the numbers come from and what they do / do not mean. */
export function ProvenanceNote({ p, ignoresCountry = false }: { p: Provenance | undefined; ignoresCountry?: boolean }) {
  const { t, i18n } = useTranslation();
  const f = useCurrentFilters();
  const reset = useFilters((s) => s.reset);
  if (!p) return null;
  const active =
    !!(f.dateFrom || f.dateTo || f.q.trim() || f.categoryIds.length || f.verification.length) ||
    (!ignoresCountry && f.countries.length > 0);
  return (
    <div className="flex flex-wrap items-start gap-x-3 gap-y-1 border-t border-slate-800 px-3 py-2 text-[11px] text-slate-500">
      <Info size={12} className="mt-0.5 shrink-0" />
      <span>
        {t("analysis.prov.dataset")}: <b className="text-slate-400">{t(`analysis.prov.${p.dataset}`, p.dataset)}</b>
      </span>
      <span>{t("analysis.prov.records", { count: p.record_count })}</span>
      <span>{t("analysis.prov.sources", { count: p.active_sources })}</span>
      <span className={p.includes_demo ? "font-semibold text-fuchsia-400" : ""}>
        {p.includes_demo ? t("analysis.prov.demoIncluded") : t("analysis.prov.realOnly")}
      </span>
      <span>
        {t("analysis.prov.generated")}: {new Date(p.generated_at).toLocaleString(i18n.language === "en" ? "en-GB" : "tr-TR")}
      </span>
      {active && (
        <span className="text-amber-400">
          {t("analysis.prov.filtered")}{" "}
          <button className="underline" onClick={reset}>
            {t("filters.reset")}
          </button>
        </span>
      )}
      <span className="basis-full text-slate-500">{t(`analysis.prov.${p.caveat}`)}</span>
    </div>
  );
}

/** Horizontal bars; value labels are always visible (no hover needed). */
export function BarList({
  rows,
  color = "#38bdf8",
  empty,
}: {
  rows: { key: string; label: ReactNode; value: number; color?: string; href?: ReactNode }[];
  color?: string;
  empty?: string;
}) {
  const { t } = useTranslation();
  const max = Math.max(1, ...rows.map((r) => r.value));
  if (!rows.length) return <div className="px-3 py-3 text-sm text-slate-500">{empty ?? t("analysis.noData")}</div>;
  return (
    <ul className="space-y-1.5 px-3 py-2">
      {rows.map((r) => (
        <li key={r.key} className="grid grid-cols-[minmax(0,10rem)_1fr_2.5rem] items-center gap-2 text-xs">
          <span className="truncate text-slate-300" title={typeof r.label === "string" ? r.label : undefined}>
            {r.label}
          </span>
          <span className="h-2.5 rounded-sm bg-slate-800">
            <span
              className="block h-full rounded-sm"
              style={{ width: `${(r.value / max) * 100}%`, background: r.color ?? color }}
            />
          </span>
          <span className="text-right text-slate-400 tabular-nums">{r.value}</span>
        </li>
      ))}
    </ul>
  );
}

export function useNumber() {
  const { i18n } = useTranslation();
  const locale = i18n.language === "en" ? "en-GB" : "tr-TR";
  return (v: number, unit: string) => {
    switch (unit) {
      case "percent_gdp":
        return `${v.toLocaleString(locale, { maximumFractionDigits: 2 })} %`;
      case "current_usd":
        return `${new Intl.NumberFormat(locale, { notation: "compact", maximumFractionDigits: 1 }).format(v)} USD`;
      case "sipri_tiv":
        return `${new Intl.NumberFormat(locale, { notation: "compact", maximumFractionDigits: 1 }).format(v)} TIV`;
      default:
        return new Intl.NumberFormat(locale, { notation: "compact", maximumFractionDigits: 1 }).format(v);
    }
  };
}

/** Indicator rows with full source attribution; several columns when comparing countries. */
export function IndicatorTable({ columns }: { columns: { title: ReactNode; items: IndicatorValue[] }[] }) {
  const { t } = useTranslation();
  const fmt = useNumber();
  const keys = [...new Set(columns.flatMap((c) => c.items.map((i) => i.key)))];
  const ORDER = ["population", "gdp", "military_expenditure", "military_expenditure_gdp", "armed_forces_personnel", "arms_exports", "arms_imports"];
  keys.sort((a, b) => ORDER.indexOf(a) - ORDER.indexOf(b));
  if (!keys.length) return <div className="px-3 py-3 text-sm text-slate-500">{t("analysis.ind.none")}</div>;
  const meta = (k: string) => columns.flatMap((c) => c.items).find((i) => i.key === k)!;
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-sm">
        <thead>
          <tr className="text-left text-[11px] text-slate-500">
            <th className="px-3 py-2">{t("analysis.ind.indicator")}</th>
            {columns.map((c, i) => (
              <th key={i} className="px-3 py-2 text-right">
                {c.title}
              </th>
            ))}
            <th className="px-3 py-2">{t("analysis.ind.source")}</th>
          </tr>
        </thead>
        <tbody>
          {keys.map((k) => {
            const m = meta(k);
            const href = safeHref(m.url);
            return (
              <tr key={k} className="border-t border-slate-800 align-top">
                <td className="px-3 py-2 text-slate-200">
                  {t(`analysis.ind.${k}`, m.name)}
                  {m.unit === "sipri_tiv" && <div className="text-[11px] text-slate-500">{t("analysis.ind.tivNote")}</div>}
                </td>
                {columns.map((c, i) => {
                  const v = c.items.find((x) => x.key === k);
                  return (
                    <td key={i} className="px-3 py-2 text-right whitespace-nowrap tabular-nums">
                      {v ? (
                        <>
                          <span className="text-slate-100">{fmt(v.value, v.unit)}</span>
                          <span className="ml-1 text-[11px] text-slate-500">({v.year})</span>
                        </>
                      ) : (
                        <span className="text-slate-600">—</span>
                      )}
                    </td>
                  );
                })}
                <td className="px-3 py-2 text-[11px] text-slate-500">
                  <div className="line-clamp-2" title={m.source_org}>
                    {m.source_org || m.dataset}
                  </div>
                  <div className="flex flex-wrap gap-x-2">
                    <span>
                      {m.dataset} · {m.license}
                    </span>
                    {href && (
                      <a className="inline-flex items-center gap-0.5 text-sky-400 hover:underline" href={href} target="_blank" rel="noopener noreferrer nofollow">
                        {m.indicator} <ExternalLink size={10} />
                      </a>
                    )}
                  </div>
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

export function Stat({ label, value, tone }: { label: ReactNode; value: ReactNode; tone?: string }) {
  return (
    <div className="rounded border border-slate-800 bg-slate-950/40 px-3 py-2">
      <div className={cx("text-lg font-semibold tabular-nums", tone ?? "text-slate-100")}>{value}</div>
      <div className="text-[11px] text-slate-500">{label}</div>
    </div>
  );
}
