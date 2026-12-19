import { ArrowLeft, Filter } from "lucide-react";
import { useMemo, useState } from "react";
import { useTranslation } from "react-i18next";
import { Link, useNavigate, useParams } from "react-router-dom";
import { EventRow } from "../features/events/EventList";
import { BarList, IndicatorTable, ProvenanceNote, Stat } from "../features/analysis/parts";
import { PastTies } from "../features/analysis/PastTies";
import { Patterns } from "../features/analysis/Patterns";
import { StateTopics } from "../features/analysis/StateTopics";
import { useFilters } from "../shared/filters";
import { categoryColor } from "../shared/geo";
import { useCategories, useCountries, useCountryProfile } from "../shared/hooks";
import { useLocalized } from "../shared/i18n";
import { ErrorBox, Loading, Panel } from "../shared/ui";

export function CountryPage() {
  const { iso2 = "" } = useParams();
  const { t } = useTranslation();
  const loc = useLocalized();
  const nav = useNavigate();
  const q = useCountryProfile(iso2);
  const cats = useCategories();
  const countries = useCountries();
  const setFilters = useFilters((s) => s.set);
  const [compare, setCompare] = useState("");
  const name = (iso: string) => loc.name(countries.data?.find((c) => c.iso2 === iso)) || iso;

  const catRows = useMemo(() => {
    const byId = new Map((cats.data ?? []).map((c) => [c.id, c]));
    return (q.data?.events.by_category ?? [])
      .map((r) => {
        const c = r.category_id != null ? byId.get(r.category_id) : undefined;
        return { key: String(r.category_id), label: c ? loc.name(c) : t("common.unknown"), value: r.events, color: categoryColor(c?.id, c?.color) };
      })
      .sort((a, b) => b.value - a.value);
  }, [q.data, cats.data, loc, t]);

  if (q.isLoading) return <Loading />;
  if (q.error) return <ErrorBox error={q.error} />;
  if (!q.data) return null;
  const { country, indicators, events } = q.data;
  const ver = events.by_verification;
  const multi = (ver.multiple_sources ?? 0) + (ver.primary_source_supported ?? 0) + (ver.human_reviewed ?? 0);

  return (
    <div className="mx-auto max-w-7xl space-y-3 p-4">
      <div className="flex flex-wrap items-center gap-3">
        <button className="btn-ghost flex items-center gap-1" onClick={() => nav(-1)}>
          <ArrowLeft size={14} /> {t("common.back")}
        </button>
        <h1 className="text-xl font-semibold text-slate-100">{loc.name(country)}</h1>
        <span className="text-xs text-slate-500">
          {country.iso2}
          {country.iso3 && ` / ${country.iso3}`}
        </span>
        <button
          className="btn-ghost ml-auto flex items-center gap-1 text-xs"
          onClick={() => {
            setFilters({ countries: [country.iso2] });
            nav("/");
          }}
        >
          <Filter size={12} /> {t("analysis.showOnMap")}
        </button>
        <Link className="btn-ghost text-xs" to={`/graph?center=country:${country.iso2}`}>
          {t("nav.graph")}
        </Link>
        <form
          className="flex items-center gap-1"
          onSubmit={(e) => {
            e.preventDefault();
            if (compare && compare !== country.iso2) nav(`/relations/${country.iso2}/${compare}`);
          }}
        >
          <select className="input py-1 text-xs" value={compare} onChange={(e) => setCompare(e.target.value)} aria-label={t("analysis.compareWith")}>
            <option value="">{t("analysis.compareWith")}</option>
            {(countries.data ?? [])
              .filter((c) => c.iso2 !== country.iso2)
              .map((c) => (
                <option key={c.iso2} value={c.iso2}>
                  {loc.name(c)}
                </option>
              ))}
          </select>
          <button className="btn-ghost text-xs" disabled={!compare}>
            {t("analysis.compare")}
          </button>
        </form>
      </div>

      <Panel title={t("analysis.reporting")}>
        <div className="grid grid-cols-2 gap-2 p-3 md:grid-cols-4">
          <Stat label={t("analysis.events")} value={events.total} />
          <Stat label={t("analysis.corroborated")} value={multi} tone="text-emerald-300" />
          <Stat label={t("analysis.singleSource")} value={ver.single_source ?? 0} tone="text-amber-300" />
          <Stat label={t("analysis.disputed")} value={ver.disputed ?? 0} tone="text-rose-300" />
        </div>
        <div className="grid gap-3 md:grid-cols-2">
          <div>
            <h3 className="px-3 pt-1 text-[11px] font-semibold text-slate-500 uppercase">{t("analysis.byCategory")}</h3>
            <BarList rows={catRows} />
          </div>
          <div>
            <h3 className="px-3 pt-1 text-[11px] font-semibold text-slate-500 uppercase">{t("analysis.monthly")}</h3>
            <BarList rows={events.monthly.map((m) => ({ key: m.month, label: m.month.slice(0, 7), value: m.events }))} />
          </div>
        </div>
        <ProvenanceNote p={events.provenance} ignoresCountry />
      </Panel>

      <StateTopics iso2={country.iso2} />

      <div className="grid gap-3 lg:grid-cols-2">
        <Patterns iso2={country.iso2} />
        <PastTies iso2={country.iso2} />
      </div>

      <div className="grid gap-3 lg:grid-cols-2">
        <Panel title={t("analysis.partners")}>
          <BarList
            color="#d97706"
            rows={(events.partners ?? []).map((p) => ({
              key: p.iso2,
              label: (
                <Link className="hover:underline" to={`/relations/${country.iso2}/${p.iso2}`}>
                  {name(p.iso2)}
                </Link>
              ),
              value: p.events,
            }))}
          />
          <p className="px-3 pb-2 text-[11px] text-amber-400/80">{t("map.relationNote")}</p>
        </Panel>
        <Panel title={t("analysis.organizations")}>
          <BarList
            color="#7c3aed"
            rows={events.organizations.map((o) => ({ key: o.name, label: o.acronym ? `${o.name} (${o.acronym})` : o.name, value: o.events }))}
          />
          <p className="px-3 pb-2 text-[11px] text-slate-500">{t("analysis.orgNote")}</p>
        </Panel>
      </div>

      <Panel title={t("analysis.ind.title")}>
        <IndicatorTable columns={[{ title: loc.name(country), items: indicators }]} />
        <p className="border-t border-slate-800 px-3 py-2 text-[11px] text-slate-500">{t("analysis.ind.note")}</p>
      </Panel>

      <Panel title={t("analysis.recent")}>
        {events.recent.length ? events.recent.map((e) => <EventRow key={e.id} e={e} />) : <div className="p-3 text-sm text-slate-500">{t("analysis.noData")}</div>}
      </Panel>
    </div>
  );
}
