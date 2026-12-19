import { useMemo, useState } from "react";
import { useTranslation } from "react-i18next";
import { useNavigate, useSearchParams } from "react-router-dom";
import { ProvenanceNote } from "../features/analysis/parts";
import { MindMap } from "../features/graph/MindMap";
import { partnersOf, strongestLinks, topicsOf } from "../features/graph/model";
import { NetworkChart } from "../features/graph/NetworkChart";
import { type Party, PartyPicker } from "../features/graph/PartyPicker";
import { useCountries, useGraph } from "../shared/hooks";
import { useLocalized } from "../shared/i18n";
import type { GraphNode } from "../shared/types";
import { cx, ErrorBox, Loading, Panel } from "../shared/ui";

const PERIODS = [null, 30, 7] as const; // days

function daysAgo(days: number): string {
  return new Date(Date.now() - days * 86_400_000).toISOString().slice(0, 10);
}

export function GraphPage() {
  const { t } = useTranslation();
  const loc = useLocalized();
  const nav = useNavigate();
  const [params, setParams] = useSearchParams();
  const center = params.get("center");
  const other = params.get("with");
  const eventCenter = !!center?.startsWith("event:");
  const [days, setDays] = useState<(typeof PERIODS)[number]>(null);
  const q = useGraph(center, eventCenter ? 30 : 200);
  const countries = useCountries();
  // the previous answer stays in the query while a new one loads; never draw it under the new center's name
  const data = q.data && q.data.center === center ? q.data : undefined;

  const label = useMemo(
    () => (n: GraphNode) => {
      if (n.type === "country") return loc.lang === "tr" ? (n.label_tr ?? n.label) : n.label;
      if (n.type === "event") return loc.title({ title: n.label, title_tr: n.label_tr ?? null, title_en: n.label_en ?? null });
      return n.acronym && n.acronym !== n.label && !n.label.includes(`(${n.acronym})`) ? `${n.label} (${n.acronym})` : n.label;
    },
    [loc],
  );
  const nameOf = (id: string | null) => {
    if (!id) return null;
    const n = data?.nodes.find((x) => x.id === id);
    return n ? label(n) : loc.name(countries.data?.find((c) => `country:${c.iso2}` === id)) || "…";
  };

  const partners = useMemo<Party[]>(
    () => (data ? partnersOf(data).map((n) => ({ id: n.id, name: label(n), type: n.type as Party["type"], count: n.weight })) : []),
    [data, label],
  );
  const network = useMemo(() => {
    if (!data || (center && !eventCenter)) return null;
    return center ? data : strongestLinks(data);
  }, [data, center, eventCenter]);
  const topics = useMemo(
    () => (data && center && !eventCenter ? topicsOf(data, other, days === null ? null : daysAgo(days)) : null),
    [data, center, eventCenter, other, days],
  );
  const found = topics?.reduce((sum, x) => sum + x.events.length, 0) ?? 0;

  const go = (c: string | null, w: string | null = null) => setParams({ ...(c ? { center: c } : {}), ...(c && w ? { with: w } : {}) });

  return (
    <div className="mx-auto flex h-full max-w-[1600px] flex-col gap-3 p-4">
      <div className="flex flex-wrap items-center gap-2">
        <h1 className="mr-2 text-xl font-semibold text-slate-100">{t("graph.title")}</h1>
        <PartyPicker
          value={nameOf(center)}
          placeholder={t("graph.pickFirst")}
          suggestions={center ? [] : partners.slice(0, 12)}
          onPick={(id) => go(id)}
          onClear={() => go(other)}
        />
        {center && !eventCenter && (
          <>
            <span className="text-sm text-slate-400">{t("graph.and")}</span>
            <PartyPicker
              value={nameOf(other)}
              placeholder={t("graph.pickSecond")}
              suggestions={partners.slice(0, 30)}
              onPick={(id) => go(center, id)}
              onClear={() => go(center)}
            />
            <div className="ml-auto flex gap-1" role="group" aria-label={t("graph.period.label")}>
              {PERIODS.map((d) => (
                <button key={d ?? "all"} className={cx("btn-ghost text-xs", days === d && "bg-slate-800 font-semibold")} aria-pressed={days === d} onClick={() => setDays(d)}>
                  {d === null ? t("graph.period.all") : t("graph.period.days", { count: d })}
                </button>
              ))}
            </div>
          </>
        )}
      </div>
      <Panel className="min-h-[560px] flex-1">
        <div className="border-b border-slate-800 px-3 py-2 text-xs text-slate-300" data-testid="graph-summary">
          {!center && t("graph.hintOverview")}
          {eventCenter && t("graph.hintEvent")}
          {topics && (
            <>
              <b>{t("graph.events", { count: found })}</b> · {t("graph.hintMap")}
            </>
          )}
        </div>
        {q.error && <ErrorBox error={q.error} />}
        {!data && !q.error && <Loading />}
        <div className="relative min-h-[480px] flex-1">
          {network && network.nodes.length > 0 && (
            <NetworkChart
              key={center ?? "overview"}
              drawn={network}
              centerId={center}
              label={label}
              onNode={(id) => (id.startsWith("event:") ? nav(`/events/${id.slice(6)}`) : go(id))}
            />
          )}
          {data && topics && topics.length > 0 && (
            <MindMap
              key={`${center}|${other}|${days}`}
              g={data}
              topics={topics}
              title={[nameOf(center), nameOf(other)].filter(Boolean).join(" + ")}
              other={other}
              label={label}
              onParty={(id) => go(center, id === other ? null : id)}
            />
          )}
          {data && (data.nodes.length === 0 || topics?.length === 0) && (
            <div className="absolute inset-0 flex items-center justify-center text-sm text-slate-500">{t("graph.nothing")}</div>
          )}
        </div>
        <div className="flex flex-wrap gap-x-4 gap-y-1 border-t border-slate-800 px-3 py-2 text-[11px] text-slate-500">
          <span className="text-amber-400/80">{t("graph.edgeNote")}</span>
          {data && !center && network && <span>{t("graph.shownLinks", { shown: network.edges.length, total: data.edges.length })}</span>}
          {data?.truncated && (
            <span className="text-amber-300">
              {center
                ? t("graph.truncated", { total: data.events_total, shown: data.nodes.filter((n) => n.type === "event").length })
                : t("graph.truncatedOverview", { nodes: data.nodes.length, total: data.events_total })}
            </span>
          )}
        </div>
        <ProvenanceNote p={data?.provenance} />
      </Panel>
    </div>
  );
}
