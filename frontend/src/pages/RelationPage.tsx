import { ArrowLeft, ArrowLeftRight } from "lucide-react";
import { useMemo } from "react";
import { useTranslation } from "react-i18next";
import { Link, useNavigate, useParams } from "react-router-dom";
import { EventRow } from "../features/events/EventList";
import { BarList, IndicatorTable, ProvenanceNote, Stat } from "../features/analysis/parts";
import { Assessment } from "../features/analysis/Assessment";
import { PastTies } from "../features/analysis/PastTies";
import { StateTopics } from "../features/analysis/StateTopics";
import { categoryColor } from "../shared/geo";
import { useCategories, useCountryPair } from "../shared/hooks";
import { useLocalized } from "../shared/i18n";
import { ErrorBox, Loading, Panel } from "../shared/ui";

export function RelationPage() {
  const { a = "", b = "" } = useParams();
  const { t } = useTranslation();
  const loc = useLocalized();
  const nav = useNavigate();
  const q = useCountryPair(a, b);
  const cats = useCategories();

  const catRows = useMemo(() => {
    const byId = new Map((cats.data ?? []).map((c) => [c.id, c]));
    return (q.data?.shared.by_category ?? [])
      .map((r) => {
        const c = r.category_id != null ? byId.get(r.category_id) : undefined;
        return { key: String(r.category_id), label: c ? loc.name(c) : t("common.unknown"), value: r.events, color: categoryColor(c?.id, c?.color) };
      })
      .sort((x, y) => y.value - x.value);
  }, [q.data, cats.data, loc, t]);

  if (q.isLoading) return <Loading />;
  if (q.error) return <ErrorBox error={q.error} />;
  if (!q.data) return null;
  const { shared, roles } = q.data;
  const A = q.data.a;
  const B = q.data.b;
  const ver = shared.by_verification;

  return (
    <div className="mx-auto max-w-7xl space-y-3 p-4">
      <div className="flex flex-wrap items-center gap-3">
        <button className="btn-ghost flex items-center gap-1" onClick={() => nav(-1)}>
          <ArrowLeft size={14} /> {t("common.back")}
        </button>
        <h1 className="flex items-center gap-2 text-xl font-semibold text-slate-100">
          <Link className="hover:underline" to={`/countries/${A.iso2}`}>
            {loc.name(A)}
          </Link>
          <ArrowLeftRight size={16} className="text-slate-500" />
          <Link className="hover:underline" to={`/countries/${B.iso2}`}>
            {loc.name(B)}
          </Link>
        </h1>
      </div>
      <p className="rounded border border-amber-700/40 bg-amber-950/30 px-3 py-2 text-xs text-amber-300">{t("analysis.pairNote")}</p>

      <Assessment a={A.iso2} b={B.iso2} />

      <Panel title={t("analysis.sharedReporting")}>
        <div className="grid grid-cols-2 gap-2 p-3 md:grid-cols-4">
          <Stat label={t("analysis.sharedEvents")} value={shared.total} />
          <Stat label={t("analysis.corroborated")} value={(ver.multiple_sources ?? 0) + (ver.primary_source_supported ?? 0) + (ver.human_reviewed ?? 0)} tone="text-emerald-300" />
          <Stat label={t("analysis.singleSource")} value={ver.single_source ?? 0} tone="text-amber-300" />
          <Stat label={t("analysis.disputed")} value={ver.disputed ?? 0} tone="text-rose-300" />
        </div>
        <div className="grid gap-3 md:grid-cols-2">
          <div>
            <h3 className="px-3 pt-1 text-[11px] font-semibold text-slate-500 uppercase">{t("analysis.byCategory")}</h3>
            <BarList rows={catRows} />
          </div>
          <div>
            <h3 className="px-3 pt-1 text-[11px] font-semibold text-slate-500 uppercase">{t("analysis.roles")}</h3>
            <BarList
              color="#78716c"
              rows={roles.map((r) => ({
                key: `${r.iso2}-${r.role}`,
                label: `${loc.name(r.iso2 === A.iso2 ? A : B)} · ${r.role ? t(`analysis.role.${r.role}`, r.role) : t("common.unknown")}`,
                value: r.events,
              }))}
            />
          </div>
        </div>
        <ProvenanceNote p={shared.provenance} ignoresCountry />
      </Panel>

      <StateTopics iso2={A.iso2} partner={B.iso2} />

      <PastTies iso2={A.iso2} partner={B.iso2} />

      <Panel title={t("analysis.ind.compare")}>
        <IndicatorTable
          columns={[
            { title: loc.name(A), items: A.indicators },
            { title: loc.name(B), items: B.indicators },
          ]}
        />
        <p className="border-t border-slate-800 px-3 py-2 text-[11px] text-slate-500">{t("analysis.ind.note")}</p>
      </Panel>

      <Panel title={t("analysis.sharedRecent")}>
        {shared.recent.length ? shared.recent.map((e) => <EventRow key={e.id} e={e} />) : <div className="p-3 text-sm text-slate-500">{t("analysis.noData")}</div>}
      </Panel>
    </div>
  );
}
