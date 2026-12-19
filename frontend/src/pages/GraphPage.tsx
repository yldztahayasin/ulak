import { GraphChart } from "echarts/charts";
import { LegendComponent, TooltipComponent } from "echarts/components";
import * as echarts from "echarts/core";
import { CanvasRenderer } from "echarts/renderers";
import { useEffect, useMemo, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { useNavigate, useSearchParams } from "react-router-dom";
import { ProvenanceNote } from "../features/analysis/parts";
import { useCountries, useGraph, useOrgSearch } from "../shared/hooks";
import { useLocalized } from "../shared/i18n";
import type { GraphNode } from "../shared/types";
import { ErrorBox, Loading, Panel } from "../shared/ui";

echarts.use([GraphChart, TooltipComponent, LegendComponent, CanvasRenderer]);

const COLORS = { country: "#38bdf8", organization: "#a78bfa", event: "#f59e0b" } as const;
const TYPES = ["country", "organization", "event"] as const;

export function GraphPage() {
  const { t } = useTranslation();
  const loc = useLocalized();
  const nav = useNavigate();
  const [params, setParams] = useSearchParams();
  const center = params.get("center");
  const q = useGraph(center);
  const countries = useCountries();
  const [orgQ, setOrgQ] = useState("");
  const orgs = useOrgSearch(orgQ);
  const ref = useRef<HTMLDivElement>(null);
  const chart = useRef<echarts.ECharts | null>(null);

  const label = useMemo(
    () => (n: GraphNode) => {
      if (n.type === "country") return loc.lang === "tr" ? (n.label_tr ?? n.label) : n.label;
      if (n.type === "event") return loc.title({ title: n.label, title_tr: n.label_tr ?? null, title_en: n.label_en ?? null });
      return n.acronym ? `${n.label} (${n.acronym})` : n.label;
    },
    [loc],
  );

  const option = useMemo(() => {
    const g = q.data;
    if (!g) return null;
    const maxW = Math.max(1, ...g.nodes.map((n) => n.weight));
    return {
      tooltip: {
        formatter: (p: { dataType: string; data: { name?: string; fullName?: string; kind?: string; value?: number; type?: string; role?: string } }) =>
          p.dataType === "node"
            ? `${echarts.format.encodeHTML(p.data.fullName ?? "")}<br/>${t(`graph.type.${p.data.kind}`)} · ${p.data.value}`
            : `${t(`graph.edge.${p.data.type}`, p.data.type ?? "")}${p.data.role ? ` (${echarts.format.encodeHTML(t(`analysis.role.${p.data.role}`, p.data.role))})` : ""} · ${p.data.value}`,
      },
      legend: [{ data: TYPES.map((k) => t(`graph.type.${k}`)), textStyle: { color: "#57524a" }, top: 4 }],
      series: [
        {
          type: "graph",
          layout: "force",
          roam: true,
          draggable: true,
          force: { repulsion: 180, edgeLength: [40, 140], gravity: 0.08 },
          categories: TYPES.map((k) => ({ name: t(`graph.type.${k}`), itemStyle: { color: COLORS[k] } })),
          label: { show: true, position: "right", color: "#2e2b27", fontSize: 10, width: 160, overflow: "truncate" },
          lineStyle: { color: "#9a9489", opacity: 0.7, curveness: 0.05 },
          emphasis: { focus: "adjacency" },
          data: g.nodes.map((n) => {
            const full = label(n);
            return {
              id: n.id,
              name: full.length > 40 ? `${full.slice(0, 38)}…` : full,
              fullName: full,
              kind: n.type,
              value: n.weight,
              category: TYPES.indexOf(n.type),
              symbol: n.type === "event" ? "rect" : "circle",
              symbolSize: (n.center ? 34 : 10) + 22 * Math.sqrt(n.weight / maxW),
              itemStyle: n.center ? { borderColor: "#141311", borderWidth: 2 } : undefined,
              label: { show: n.type !== "event" || g.nodes.length < 25 },
            };
          }),
          links: g.edges.map((e) => ({
            source: e.source,
            target: e.target,
            value: e.weight,
            type: e.type,
            role: e.role,
            lineStyle: { width: Math.min(6, 0.8 + e.weight), type: e.type === "co_occurrence" ? "solid" : e.type === "involves" || e.type === "mentions" ? "dashed" : "solid", color: ["related", "follow_up", "supersedes"].includes(e.type) ? "#f472b6" : undefined },
          })),
        },
      ],
    };
  }, [q.data, label, t]);

  useEffect(() => {
    if (!ref.current) return;
    chart.current = echarts.init(ref.current, undefined, { renderer: "canvas" });
    const ro = new ResizeObserver(() => chart.current?.resize());
    ro.observe(ref.current);
    chart.current.on("click", (p) => {
      const d = p.data as { id?: string } | undefined;
      if (p.dataType !== "node" || !d?.id) return;
      if (d.id.startsWith("event:")) nav(`/events/${d.id.slice(6)}`);
      else setParams({ center: d.id });
    });
    return () => {
      ro.disconnect();
      chart.current?.dispose();
    };
  }, [nav, setParams]);

  useEffect(() => {
    if (option) chart.current?.setOption(option, true);
  }, [option]);

  const centerNode = q.data?.nodes.find((n) => n.id === center);

  return (
    <div className="mx-auto flex h-full max-w-[1600px] flex-col gap-3 p-4">
      <div className="flex flex-wrap items-center gap-2">
        <h1 className="mr-2 text-xl font-semibold text-slate-100">{t("graph.title")}</h1>
        <select
          className="input w-56 py-1 text-xs"
          value={center?.startsWith("country:") ? center : ""}
          onChange={(e) => setParams(e.target.value ? { center: e.target.value } : {})}
          aria-label={t("graph.pickCountry")}
        >
          <option value="">{t("graph.pickCountry")}</option>
          {(countries.data ?? []).map((c) => (
            <option key={c.iso2} value={`country:${c.iso2}`}>
              {loc.name(c)}
            </option>
          ))}
        </select>
        <div className="relative">
          <input className="input w-56 py-1 text-xs" placeholder={t("graph.pickOrg")} value={orgQ} onChange={(e) => setOrgQ(e.target.value)} />
          {orgQ.length >= 2 && (orgs.data?.length ?? 0) > 0 && (
            <ul className="absolute z-10 mt-1 w-72 rounded border border-slate-700 bg-slate-900 text-xs shadow-lg">
              {orgs.data!.map((o) => (
                <li key={o.id}>
                  <button
                    className="block w-full px-2 py-1 text-left hover:bg-slate-800"
                    onClick={() => {
                      setParams({ center: `org:${o.id}` });
                      setOrgQ("");
                    }}
                  >
                    {o.name}
                    {o.acronym && ` (${o.acronym})`} <span className="text-slate-500">· {o.events}</span>
                  </button>
                </li>
              ))}
            </ul>
          )}
        </div>
        {center && (
          <button className="btn-ghost text-xs" onClick={() => setParams({})}>
            {t("graph.overview")}
          </button>
        )}
        <span className="ml-auto text-xs text-slate-400">
          {centerNode ? `${t("graph.centered")}: ${label(centerNode)}` : t("graph.overviewNote")}
        </span>
      </div>
      <Panel className="min-h-[560px] flex-1">
        {q.error && <ErrorBox error={q.error} />}
        {q.isLoading && <Loading />}
        <div className="relative min-h-[520px] flex-1">
          <div ref={ref} className="absolute inset-0" />
          {q.data && q.data.nodes.length === 0 && (
            <div className="absolute inset-0 flex items-center justify-center text-sm text-slate-500">{t("analysis.noData")}</div>
          )}
        </div>
        <div className="flex flex-wrap gap-x-4 gap-y-1 border-t border-slate-800 px-3 py-2 text-[11px] text-slate-500">
          <span>{t("graph.howto")}</span>
          <span className="text-amber-400/80">{t("graph.edgeNote")}</span>
          {q.data?.truncated && (
            <span className="text-amber-300">
              {q.data.center
                ? t("graph.truncated", { total: q.data.events_total })
                : t("graph.truncatedOverview", { nodes: q.data.nodes.length, total: q.data.events_total })}
            </span>
          )}
        </div>
        <ProvenanceNote p={q.data?.provenance} />
      </Panel>
    </div>
  );
}
