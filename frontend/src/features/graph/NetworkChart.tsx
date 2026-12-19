import { GraphChart } from "echarts/charts";
import { LegendComponent, TooltipComponent } from "echarts/components";
import * as echarts from "echarts/core";
import { CanvasRenderer } from "echarts/renderers";
import { useEffect, useMemo, useRef } from "react";
import { useTranslation } from "react-i18next";
import type { GraphEdge, GraphNode } from "../../shared/types";
import { COLORS } from "./colors";

echarts.use([GraphChart, TooltipComponent, LegendComponent, CanvasRenderer]);

const TYPES = ["country", "organization", "event"] as const;
const EVENT_LINKS = ["related", "follow_up", "supersedes"];

type TipData = { fullName?: string; kind?: string; value?: number; type?: string; role?: string };

/** Node-link picture: the overview (no center) and the surroundings of a single event. */
export function NetworkChart({
  drawn,
  centerId,
  label,
  onNode,
}: {
  drawn: { nodes: GraphNode[]; edges: GraphEdge[] };
  centerId: string | null;
  label: (n: GraphNode) => string;
  onNode: (id: string) => void;
}) {
  const { t } = useTranslation();
  const ref = useRef<HTMLDivElement>(null);
  const chart = useRef<echarts.ECharts | null>(null);
  const click = useRef(onNode);
  useEffect(() => {
    click.current = onNode;
  }, [onNode]);

  const option = useMemo(() => {
    const maxNode = Math.max(1, ...drawn.nodes.filter((n) => n.id !== centerId).map((n) => n.weight));
    const maxEdge = Math.max(1, ...drawn.edges.map((e) => e.weight));
    const types = TYPES.filter((k) => drawn.nodes.some((n) => n.type === k));
    const nodeTip = (d: TipData) =>
      `${echarts.format.encodeHTML(d.fullName ?? "")}<br/>${t(`graph.type.${d.kind}`)}${d.kind === "event" ? "" : ` · ${t("graph.events", { count: d.value ?? 0 })}`}`;
    const edgeTip = (d: TipData) =>
      `${t(`graph.edge.${d.type}`, d.type ?? "")}${d.role ? ` (${echarts.format.encodeHTML(t(`analysis.role.${d.role}`, d.role))})` : ""} · ${d.value}`;
    return {
      tooltip: { formatter: (p: { dataType: string; data: TipData }) => (p.dataType === "node" ? nodeTip(p.data) : edgeTip(p.data)) },
      legend: [{ data: types.map((k) => t(`graph.type.${k}`)), textStyle: { color: "#57524a" }, top: 4 }],
      series: [
        {
          type: "graph",
          layout: "force",
          top: 48,
          bottom: 28,
          roam: true,
          draggable: true,
          // settled before the first paint: nodes do not drift while being read
          force:
            centerId === null
              ? { repulsion: [400, 1400], edgeLength: [70, 170], gravity: 0.2, layoutAnimation: false }
              : { repulsion: 330, edgeLength: [40, 120], gravity: 0.1, layoutAnimation: false },
          categories: types.map((k) => ({ name: t(`graph.type.${k}`), itemStyle: { color: COLORS[k] } })),
          label: { show: true, position: "right", color: "#2e2b27", fontSize: 11, width: 170, overflow: "truncate", textBorderColor: "#fbfaf7", textBorderWidth: 3 },
          labelLayout: { hideOverlap: true },
          lineStyle: { color: "#9a9489", curveness: 0.05 },
          emphasis: { focus: "adjacency", label: { show: true } },
          blur: { itemStyle: { opacity: 0.15 }, lineStyle: { opacity: 0.05 }, label: { opacity: 0.15 } },
          data: drawn.nodes.map((n, i) => {
            const full = label(n);
            const isCenter = n.id === centerId;
            return {
              id: n.id,
              name: full,
              fullName: full,
              kind: n.type,
              value: n.weight,
              // Overview: fixed start on a spiral, so the same data always gives the same picture. The chart scales to
              // these points, so a handful of nodes around one event would be zoomed far out of the frame.
              ...(centerId === null ? { x: 12 * i * Math.cos(i * 2.4), y: 12 * i * Math.sin(i * 2.4) } : {}),
              category: types.indexOf(n.type),
              symbol: n.type === "event" ? "rect" : "circle",
              symbolSize: isCenter ? 30 : n.type === "event" ? 12 : 10 + 24 * Math.sqrt(n.weight / maxNode),
              itemStyle: isCenter ? { borderColor: "#141311", borderWidth: 2 } : undefined,
              label: { show: isCenter || n.type !== "event" || drawn.nodes.length < 25 },
            };
          }),
          links: drawn.edges.map((e) => ({
            source: e.source,
            target: e.target,
            value: e.weight,
            type: e.type,
            role: e.role,
            lineStyle: {
              width: 1 + 6 * ((e.weight - 1) / Math.max(1, maxEdge - 1)),
              opacity: 0.35 + 0.45 * (e.weight / maxEdge),
              type: e.type === "involves" || e.type === "mentions" ? "dashed" : "solid",
              ...(EVENT_LINKS.includes(e.type) ? { color: "#f472b6" } : {}),
            },
          })),
        },
      ],
    };
  }, [drawn, centerId, label, t]);

  useEffect(() => {
    if (!ref.current) return;
    chart.current = echarts.init(ref.current, undefined, { renderer: "canvas" });
    const ro = new ResizeObserver(() => chart.current?.resize());
    ro.observe(ref.current);
    chart.current.on("click", (p) => {
      const d = p.data as { id?: string } | undefined;
      if (p.dataType === "node" && d?.id) click.current(d.id);
    });
    return () => {
      ro.disconnect();
      chart.current?.dispose();
    };
  }, []);

  useEffect(() => {
    chart.current?.setOption(option, true);
  }, [option]);

  return <div ref={ref} className="absolute inset-0" data-testid="graph-network" />;
}
