import { ArrowRight } from "lucide-react";
import { useState } from "react";
import { useTranslation } from "react-i18next";
import { Link } from "react-router-dom";
import { useCategories } from "../../shared/hooks";
import { useLocalized } from "../../shared/i18n";
import type { GraphData, GraphNode } from "../../shared/types";
import { cx } from "../../shared/ui";
import { COLORS } from "./colors";
import { partiesOf, type Topic } from "./model";

const PAGE = 10;
const ROW = 46;
// [left, width] of the columns in % of the width
const COL = { center: [0, 14], topic: [19, 19], event: [43, 33], party: [81, 19] } as const;
const end = (c: readonly [number, number]) => c[0] + c[1];

/** Center → topics → events → who is in the event. One topic and one event are open at a time, so it never fills up. */
export function MindMap({
  g,
  topics,
  title,
  other,
  label,
  onParty,
}: {
  g: GraphData;
  topics: Topic[];
  title: string;
  other: string | null;
  label: (n: GraphNode) => string;
  onParty: (id: string) => void;
}) {
  const { t } = useTranslation();
  const loc = useLocalized();
  const categories = useCategories();
  const [topicId, setTopicId] = useState<number | null | undefined>(undefined); // undefined: nothing chosen yet → the largest
  const [closed, setClosed] = useState(false);
  const [eventId, setEventId] = useState<string | null>(null);
  const [limit, setLimit] = useState(PAGE);

  const ti = closed ? -1 : Math.max(0, topics.findIndex((x) => x.id === topicId));
  const events = topics[ti]?.events ?? [];
  const shown = events.slice(0, limit);
  const ei = shown.findIndex((e) => e.id === eventId);
  const parties = ei >= 0 ? partiesOf(g, shown[ei].id) : [];

  const mid = (i: number) => i * ROW + ROW / 2;
  const rows = Math.max(topics.length, shown.length + (events.length > shown.length ? 1 : 0), ei >= 0 ? parties.length + 1 : 0, 4);
  const height = rows * ROW;
  const centerY = Math.max(28, mid((topics.length - 1) / 2));
  // next to the opened event, but never above the first or below the last row
  const partyStart = Math.max(0, Math.min(ei - Math.floor(parties.length / 2), rows - parties.length - 1));

  const name = (id: number | null) => loc.name(categories.data?.find((c) => c.id === id)) || t("graph.noTopic");
  const color = (id: number | null) => categories.data?.find((c) => c.id === id)?.color ?? "#9a9489";
  const line = (key: string, x1: number, y1: number, x2: number, y2: number, stroke: string, on: boolean) => (
    <path
      key={key}
      d={`M${x1},${y1} C${(x1 + x2) / 2},${y1} ${(x1 + x2) / 2},${y2} ${x2},${y2}`}
      fill="none"
      stroke={stroke}
      strokeWidth={on ? 2.5 : 1.25}
      opacity={on ? 1 : 0.5}
      vectorEffect="non-scaling-stroke"
    />
  );
  const box = (c: readonly [number, number], row: number) => ({ left: `${c[0]}%`, width: `${c[1]}%`, top: row * ROW + 3, height: ROW - 6 });
  const item = "absolute flex items-center gap-2 rounded border bg-slate-900 px-2 text-left text-xs text-slate-200 hover:bg-slate-800";

  return (
    <div className="absolute inset-0 overflow-auto p-4" data-testid="graph-map">
      <div className="relative min-w-[900px]" style={{ height }}>
        <svg className="absolute inset-0 h-full w-full" viewBox={`0 0 100 ${height}`} preserveAspectRatio="none" aria-hidden>
          {topics.map((x, i) => line(`t${x.id}`, end(COL.center), centerY, COL.topic[0], mid(i), color(x.id), i === ti))}
          {ti >= 0 && shown.map((e, i) => line(e.id, end(COL.topic), mid(ti), COL.event[0], mid(i), color(topics[ti].id), i === ei))}
          {parties.map((p, i) => line(p.id, end(COL.event), mid(ei), COL.party[0], mid(partyStart + 1 + i), COLORS[p.type], true))}
        </svg>
        <div
          className="absolute flex items-center justify-center rounded-lg border-2 border-sky-500 bg-slate-900 px-2 text-center text-sm font-semibold text-slate-100"
          style={{ left: 0, width: `${COL.center[1]}%`, top: centerY - 28, height: 56 }}
        >
          <span className="line-clamp-2">{title}</span>
        </div>
        {topics.map((x, i) => (
          <button
            key={String(x.id)}
            data-testid="graph-topic"
            aria-expanded={i === ti}
            className={cx(item, i === ti ? "border-slate-400 font-semibold" : "border-slate-700")}
            style={box(COL.topic, i)}
            onClick={() => {
              setClosed(i === ti);
              setTopicId(x.id);
              setEventId(null);
              setLimit(PAGE);
            }}
          >
            <span className="h-2.5 w-2.5 shrink-0 rounded-full" style={{ background: color(x.id) }} />
            <span className="line-clamp-2 flex-1">{name(x.id)}</span>
            <span className="rounded-full bg-slate-800 px-1.5 text-slate-300">{x.events.length}</span>
          </button>
        ))}
        {shown.map((e, i) => (
          <button
            key={e.id}
            data-testid="graph-event"
            title={label(e)}
            aria-expanded={i === ei}
            className={cx(item, i === ei ? "border-amber-500 font-semibold" : "border-slate-700")}
            style={box(COL.event, i)}
            onClick={() => setEventId(i === ei ? null : e.id)}
          >
            <span className="w-16 shrink-0 tabular-nums text-slate-500">{loc.date(e.date)}</span>
            <span className="line-clamp-2">{label(e)}</span>
          </button>
        ))}
        {events.length > shown.length && (
          <button className={cx(item, "justify-center border-dashed border-slate-700")} style={box(COL.event, shown.length)} onClick={() => setLimit(limit + PAGE)}>
            {t("graph.more", { count: events.length - shown.length })}
          </button>
        )}
        {ei >= 0 && (
          <Link className={cx(item, "justify-center border-amber-500 font-semibold")} style={box(COL.party, partyStart)} to={`/events/${shown[ei].id.slice(6)}`}>
            {t("graph.openEvent")} <ArrowRight size={13} />
          </Link>
        )}
        {parties.map((p, i) => (
          <button
            key={p.id}
            data-testid="graph-party"
            title={t("graph.pairWith", { name: label(p) })}
            aria-pressed={p.id === other}
            className={cx(item, p.id === other ? "border-sky-500 font-semibold" : "border-slate-700")}
            style={box(COL.party, partyStart + 1 + i)}
            onClick={() => onParty(p.id)}
          >
            <span className="h-2.5 w-2.5 shrink-0 rounded-full" style={{ background: COLORS[p.type] }} />
            <span className="line-clamp-2">{label(p)}</span>
          </button>
        ))}
      </div>
    </div>
  );
}
