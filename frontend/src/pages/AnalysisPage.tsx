import { useMemo } from "react";
import { useTranslation } from "react-i18next";
import { Link } from "react-router-dom";
import { Patterns } from "../features/analysis/Patterns";
import { BarList, ProvenanceNote, Stat } from "../features/analysis/parts";
import { categoryColor } from "../shared/geo";
import { useCategories, useCountries, useOverview, useRanking } from "../shared/hooks";
import { useLocalized } from "../shared/i18n";
import type { VerificationStatus } from "../shared/types";
import { Badge, ErrorBox, Loading, Panel, VerificationBadge } from "../shared/ui";

const VSTATUS: VerificationStatus[] = [
  "single_source",
  "multiple_sources",
  "primary_source_supported",
  "human_reviewed",
  "disputed",
  "retracted",
  "unverified",
];

function pct(a: number, b: number) {
  return b ? `${Math.round((a / b) * 100)} %` : "—";
}

export function AnalysisPage() {
  const { t } = useTranslation();
  const loc = useLocalized();
  const ranking = useRanking();
  const ov = useOverview();
  const cats = useCategories();
  const countries = useCountries();
  const name = (iso: string) => loc.name(countries.data?.find((c) => c.iso2 === iso)) || iso;

  const matrix = useMemo(() => {
    const rows = new Map<string, { id: number | null; cells: Record<string, number>; total: number }>();
    for (const r of ov.data?.category_verification ?? []) {
      const k = String(r.category_id);
      const row = rows.get(k) ?? { id: r.category_id, cells: {}, total: 0 };
      row.cells[r.verification_status] = (row.cells[r.verification_status] ?? 0) + r.events;
      row.total += r.events;
      rows.set(k, row);
    }
    const used = VSTATUS.filter((s) => [...rows.values()].some((r) => r.cells[s]));
    return { rows: [...rows.values()].sort((a, b) => b.total - a.total), used };
  }, [ov.data]);
  const maxCell = Math.max(1, ...matrix.rows.flatMap((r) => Object.values(r.cells)));
  const catOf = (id: number | null) => cats.data?.find((c) => c.id === id);
  const dq = ov.data?.data_quality;

  return (
    <div className="mx-auto max-w-7xl space-y-3 p-4">
      <h1 className="text-xl font-semibold text-slate-100">{t("analysis.title")}</h1>
      <p className="text-xs text-slate-400">{t("analysis.intro")}</p>
      {(ranking.error || ov.error) && <ErrorBox error={ranking.error ?? ov.error} />}

      <Patterns />

      <Panel title={t("analysis.quality")}>
        {!dq ? (
          <Loading />
        ) : (
          <div className="grid grid-cols-2 gap-2 p-3 md:grid-cols-5">
            <Stat label={t("analysis.events")} value={dq.events} />
            <Stat label={t("analysis.withDate")} value={`${dq.with_event_date} (${pct(dq.with_event_date, dq.events)})`} />
            <Stat label={t("analysis.withCountry")} value={`${dq.with_country} (${pct(dq.with_country, dq.events)})`} />
            <Stat label={t("analysis.multiSourced")} value={`${dq.multi_source} (${pct(dq.multi_source, dq.events)})`} tone="text-emerald-300" />
            <Stat label={t("analysis.disputed")} value={dq.disputed} tone="text-rose-300" />
          </div>
        )}
        <ProvenanceNote p={ov.data?.provenance} />
      </Panel>

      <div className="grid gap-3 lg:grid-cols-[minmax(0,1fr)_minmax(0,1.4fr)]">
        <Panel title={t("analysis.ranking")}>
          {ranking.isLoading ? (
            <Loading />
          ) : (
            <div className="max-h-[28rem] overflow-y-auto">
              <table className="w-full text-sm">
                <thead className="sticky top-0 bg-slate-900">
                  <tr className="text-left text-[11px] text-slate-500">
                    <th className="px-3 py-2">#</th>
                    <th className="px-3 py-2">{t("analysis.country")}</th>
                    <th className="px-3 py-2 text-right">{t("analysis.events")}</th>
                    <th className="px-3 py-2 text-right">{t("analysis.multiSourced")}</th>
                  </tr>
                </thead>
                <tbody>
                  {(ranking.data?.countries ?? []).map((c, i) => (
                    <tr key={c.iso2} className="border-t border-slate-800">
                      <td className="px-3 py-1.5 text-xs text-slate-500">{i + 1}</td>
                      <td className="px-3 py-1.5">
                        <Link className="text-slate-100 hover:underline" to={`/countries/${c.iso2}`}>
                          {name(c.iso2)}
                        </Link>
                      </td>
                      <td className="px-3 py-1.5 text-right tabular-nums">{c.events}</td>
                      <td className="px-3 py-1.5 text-right text-emerald-300 tabular-nums">{c.multi_source}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          <ProvenanceNote p={ranking.data?.provenance} />
        </Panel>

        <Panel title={t("analysis.matrix")}>
          {ov.isLoading ? (
            <Loading />
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-xs">
                <thead>
                  <tr className="text-left text-[11px] text-slate-500">
                    <th className="px-3 py-2">{t("filters.categories")}</th>
                    {matrix.used.map((s) => (
                      <th key={s} className="px-1 py-2 text-center">
                        <VerificationBadge status={s} />
                      </th>
                    ))}
                    <th className="px-3 py-2 text-right">Σ</th>
                  </tr>
                </thead>
                <tbody>
                  {matrix.rows.map((r) => {
                    const c = catOf(r.id);
                    return (
                      <tr key={String(r.id)} className="border-t border-slate-800">
                        <td className="flex items-center gap-1.5 px-3 py-1.5 text-slate-300">
                          <span className="h-2 w-2 shrink-0 rounded-full" style={{ background: categoryColor(c?.id, c?.color) }} />
                          {c ? loc.name(c) : t("common.unknown")}
                        </td>
                        {matrix.used.map((s) => {
                          const v = r.cells[s] ?? 0;
                          return (
                            <td key={s} className="px-1 py-1 text-center tabular-nums">
                              <span
                                className="block rounded px-1 py-0.5 text-slate-100"
                                style={{ background: v ? `rgba(2,132,199,${0.12 + 0.6 * (v / maxCell)})` : "transparent" }}
                              >
                                {v || <span className="text-slate-700">·</span>}
                              </span>
                            </td>
                          );
                        })}
                        <td className="px-3 py-1.5 text-right text-slate-400 tabular-nums">{r.total}</td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
          <ProvenanceNote p={ov.data?.provenance} />
        </Panel>
      </div>

      <div className="grid gap-3 lg:grid-cols-2">
        <Panel title={t("analysis.sourceShare")}>
          <BarList
            rows={(ov.data?.sources ?? []).map((s) => ({
              key: s.source_id,
              label: (
                <span>
                  {s.name}
                  {s.is_primary && <Badge className="ml-1 bg-sky-600/20 text-sky-300">{t("sources.primary")}</Badge>}
                </span>
              ),
              value: s.events,
            }))}
          />
          <p className="px-3 pb-2 text-[11px] text-slate-500">{t("analysis.sourceNote")}</p>
        </Panel>
        <Panel title={t("analysis.eventStatus")}>
          <BarList
            color="#78716c"
            rows={Object.entries(ov.data?.event_status ?? {})
              .sort((a, b) => b[1] - a[1])
              .map(([k, v]) => ({ key: k, label: t(`eventStatus.${k}`, k), value: v }))}
          />
          <p className="px-3 pb-2 text-[11px] text-slate-500">{t("analysis.statusNote")}</p>
        </Panel>
      </div>
    </div>
  );
}
