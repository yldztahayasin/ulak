import { useMemo, useState } from "react";
import { BarChart3 } from "lucide-react";
import { useTranslation } from "react-i18next";
import { Link } from "react-router-dom";
import { useFilters } from "../../shared/filters";
import { categoryColor } from "../../shared/geo";
import { useCategories, useCountries } from "../../shared/hooks";
import { useLocalized } from "../../shared/i18n";
import { Panel, cx } from "../../shared/ui";
import { SavedFilters } from "./SavedFilters";

const STATUSES = ["single_source", "multiple_sources", "primary_source_supported", "human_reviewed", "disputed"];

export function FilterPanel() {
  const { t } = useTranslation();
  const loc = useLocalized();
  const f = useFilters();
  const cats = useCategories();
  const countries = useCountries();
  const [countryQuery, setCountryQuery] = useState("");

  const countryName = useMemo(() => {
    const m = new Map<string, string>();
    countries.data?.forEach((c) => m.set(c.iso2, loc.name(c)));
    return m;
  }, [countries.data, loc]);

  const matches = useMemo(() => {
    const q = countryQuery.trim().toLocaleLowerCase(loc.lang);
    if (q.length < 2) return [];
    return (countries.data ?? [])
      .filter((c) => !f.countries.includes(c.iso2))
      .filter((c) => [c.name_tr, c.name_en, c.iso2].some((n) => n.toLocaleLowerCase(loc.lang).includes(q)))
      .slice(0, 8);
  }, [countryQuery, countries.data, f.countries, loc.lang]);

  const allCategories = !!cats.data?.length && cats.data.every((c) => f.categoryIds.includes(c.id));

  return (
    <Panel
      title={t("filters.title")}
      actions={
        <button className="btn-ghost text-xs" onClick={f.reset}>
          {t("filters.reset")}
        </button>
      }
      className="h-full"
    >
      <div className="flex-1 space-y-4 overflow-y-auto p-3 text-sm">
        <input className="input" placeholder={t("filters.search")} value={f.q} onChange={(e) => f.set({ q: e.target.value })} />

        <div className="grid grid-cols-2 gap-2">
          <label className="text-xs text-slate-400">
            {t("filters.dateFrom")}
            <input type="date" className="input mt-1" value={f.dateFrom ?? ""} onChange={(e) => f.set({ dateFrom: e.target.value || null })} />
          </label>
          <label className="text-xs text-slate-400">
            {t("filters.dateTo")}
            <input type="date" className="input mt-1" value={f.dateTo ?? ""} onChange={(e) => f.set({ dateTo: e.target.value || null })} />
          </label>
        </div>

        <div>
          <h3 className="mb-1.5 text-xs text-slate-400">{t("filters.countries")}</h3>
          <div className="mb-2 flex flex-wrap gap-1">
            {f.countries.map((iso) => (
              <span key={iso} className="chip flex items-center gap-1 border-sky-600 bg-sky-900/40 text-sky-200">
                <Link to={`/countries/${iso}`} title={t("analysis.profile")} aria-label={t("analysis.profile")}>
                  <BarChart3 size={11} />
                </Link>
                <button onClick={() => f.toggle("countries", iso)}>{countryName.get(iso) ?? iso} ×</button>
              </span>
            ))}
          </div>
          <div className="relative">
            <input className="input" placeholder={t("filters.addCountry")} value={countryQuery} onChange={(e) => setCountryQuery(e.target.value)} />
            {matches.length > 0 && (
              <ul className="absolute z-10 mt-1 w-full rounded border border-slate-700 bg-slate-900 shadow-lg">
                {matches.map((c) => (
                  <li key={c.iso2}>
                    <button
                      className="w-full px-2 py-1 text-left text-sm hover:bg-slate-800"
                      onClick={() => {
                        f.toggle("countries", c.iso2);
                        setCountryQuery("");
                      }}
                    >
                      {loc.name(c)} <span className="text-slate-500">{c.iso2}</span>
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </div>
        </div>

        <div>
          <div className="mb-1.5 flex items-center justify-between">
            <h3 className="text-xs text-slate-400">{t("filters.categories")}</h3>
            {!!cats.data?.length && (
              <button
                className="btn-ghost text-xs"
                onClick={() => f.set({ categoryIds: allCategories ? [] : cats.data.map((c) => c.id) })}
              >
                {t(allCategories ? "filters.clearAll" : "filters.selectAll")}
              </button>
            )}
          </div>
          <div className="space-y-1">
            {cats.data?.map((c) => {
              const on = f.categoryIds.includes(c.id);
              return (
                <label key={c.id} className="flex cursor-pointer items-center gap-2 text-sm">
                  <input type="checkbox" checked={on} onChange={() => f.toggle("categoryIds", c.id)} />
                  <span className="h-2.5 w-2.5 rounded-full" style={{ background: categoryColor(c.id, c.color) }} />
                  <span className={cx(on ? "text-slate-100" : "text-slate-300")}>{loc.name(c)}</span>
                </label>
              );
            })}
          </div>
        </div>

        <div>
          <h3 className="mb-1.5 text-xs text-slate-400">{t("filters.verification")}</h3>
          <div className="flex flex-wrap gap-1">
            {STATUSES.map((s) => {
              const on = f.verification.includes(s);
              return (
                <span
                  key={s}
                  className={cx("chip", on ? "border-sky-500 bg-sky-900/40 text-sky-200" : "border-slate-700 text-slate-400")}
                  onClick={() => f.toggle("verification", s)}
                >
                  {t(`verification.${s}`)}
                </span>
              );
            })}
          </div>
        </div>

        <label className="flex items-center gap-2 border-t border-slate-800 pt-3 text-xs text-slate-300">
          <input type="checkbox" checked={f.hasVideo} onChange={(e) => f.set({ hasVideo: e.target.checked })} />
          {t("filters.hasVideo")}
        </label>
        <SavedFilters />
      </div>
    </Panel>
  );
}
