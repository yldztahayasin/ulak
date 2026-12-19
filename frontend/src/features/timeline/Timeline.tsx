import { BarChart } from "echarts/charts";
import { BrushComponent, GridComponent, TooltipComponent } from "echarts/components";
import * as echarts from "echarts/core";
import { CanvasRenderer } from "echarts/renderers";
import { useEffect, useMemo, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { useFilters } from "../../shared/filters";
import { categoryColor } from "../../shared/geo";
import { useCategories, useTimeline } from "../../shared/hooks";
import { useLocalized } from "../../shared/i18n";
import { Panel, cx } from "../../shared/ui";

echarts.use([BarChart, GridComponent, TooltipComponent, BrushComponent, CanvasRenderer]);

type Interval = "day" | "week" | "month";

export function Timeline() {
  const { t } = useTranslation();
  const loc = useLocalized();
  const [interval, setInterval] = useState<Interval>("day");
  const { data } = useTimeline(interval);
  const cats = useCategories();
  const setFilters = useFilters((s) => s.set);
  const ref = useRef<HTMLDivElement>(null);
  const chart = useRef<echarts.ECharts | null>(null);

  const { days, series } = useMemo(() => {
    const buckets = data?.buckets ?? {};
    const days = Object.keys(buckets).sort();
    const catIds = new Set<string>();
    days.forEach((d) => Object.keys(buckets[d]).forEach((c) => catIds.add(c)));
    const byId = new Map((cats.data ?? []).map((c) => [String(c.id), c]));
    const series = [...catIds].map((cid) => {
      const c = byId.get(cid);
      return {
        name: c ? loc.name(c) : t("common.unknown"),
        type: "bar" as const,
        stack: "all",
        barMaxWidth: 18,
        itemStyle: { color: categoryColor(c ? c.id : null, c?.color) },
        data: days.map((d) => buckets[d][cid] ?? 0),
      };
    });
    return { days, series };
  }, [data, cats.data, loc, t]);

  useEffect(() => {
    if (!ref.current) return;
    chart.current = echarts.init(ref.current, undefined, { renderer: "canvas" });
    const ro = new ResizeObserver(() => chart.current?.resize());
    ro.observe(ref.current);
    return () => {
      ro.disconnect();
      chart.current?.dispose();
    };
  }, []);

  useEffect(() => {
    const c = chart.current;
    if (!c) return;
    c.setOption(
      {
        grid: { left: 32, right: 12, top: 10, bottom: 22 },
        tooltip: { trigger: "axis", axisPointer: { type: "shadow" }, backgroundColor: "#fdfcfa", borderColor: "#ddd8cd", textStyle: { color: "#2e2b27", fontSize: 11 } },
        xAxis: { type: "category", data: days, axisLabel: { color: "#6b655c", fontSize: 10 }, axisLine: { lineStyle: { color: "#ddd8cd" } } },
        yAxis: { type: "value", minInterval: 1, axisLabel: { color: "#6b655c", fontSize: 10 }, splitLine: { lineStyle: { color: "#ece8e0" } } },
        brush: { toolbox: [], xAxisIndex: 0, brushStyle: { color: "rgba(2,132,199,0.12)", borderColor: "#0284c7" } },
        series,
      },
      { replaceMerge: ["series"] },
    );
    c.dispatchAction({ type: "takeGlobalCursor", key: "brush", brushOption: { brushType: "lineX", brushMode: "single" } });
    const onBrushEnd = (e: unknown) => {
      const area = (e as { areas?: { coordRange?: [number, number] }[] }).areas?.[0];
      if (!area?.coordRange) return;
      const [a, b] = area.coordRange;
      const from = days[Math.max(0, a)];
      let to = days[Math.min(days.length - 1, b)];
      if (to && interval !== "day") {
        const end = new Date(`${to}T00:00:00Z`);
        if (interval === "week") end.setUTCDate(end.getUTCDate() + 6);
        else end.setUTCMonth(end.getUTCMonth() + 1, 0);
        to = end.toISOString().slice(0, 10);
      }
      if (from && to) setFilters({ dateFrom: from, dateTo: to });
      c.dispatchAction({ type: "brush", areas: [] });
    };
    c.on("brushEnd", onBrushEnd);
    return () => {
      c.off("brushEnd", onBrushEnd);
    };
  }, [days, series, interval, setFilters]);

  return (
    <Panel
      title={t("timeline.title")}
      className="h-full"
      actions={
        <div className="flex items-center gap-1 text-xs">
          {(["day", "week", "month"] as Interval[]).map((i) => (
            <button key={i} className={cx("btn-ghost", interval === i && "bg-slate-800 text-sky-300")} onClick={() => setInterval(i)}>
              {t(`timeline.${i}`)}
            </button>
          ))}
        </div>
      }
    >
      <div ref={ref} className="min-h-0 flex-1" title={t("timeline.basis")} />
    </Panel>
  );
}
