import type { GraphData, GraphEdge, GraphNode } from "../../shared/types";

const LINKS_PER_NODE = 2;

const byWeight = (a: { weight: number; id: string }, b: { weight: number; id: string }) =>
  b.weight - a.weight || (a.id < b.id ? -1 : 1);

/** Overview: the strongest links of every node, so weakly connected nodes keep theirs too. The page shows both counts. */
export function strongestLinks(g: Pick<GraphData, "nodes" | "edges">): { nodes: GraphNode[]; edges: GraphEdge[] } {
  const keep = new Set<GraphEdge>();
  for (const n of g.nodes)
    g.edges
      .filter((e) => e.source === n.id || e.target === n.id)
      .map((e) => ({ e, weight: e.weight, id: `${e.source}|${e.target}` }))
      .sort(byWeight)
      .slice(0, LINKS_PER_NODE)
      .forEach((x) => keep.add(x.e));
  const edges = g.edges.filter((e) => keep.has(e));
  const linked = new Set(edges.flatMap((e) => [e.source, e.target]));
  return { nodes: g.nodes.filter((n) => linked.has(n.id)), edges };
}

/** Countries and organizations recorded in an event, without the center (it is in every event). */
export function partiesOf(g: GraphData, eventId: string): GraphNode[] {
  const ids = new Set(g.edges.filter((e) => e.source === eventId).map((e) => e.target));
  return g.nodes.filter((n) => n.type !== "event" && n.id !== g.center && ids.has(n.id)).sort(byWeight);
}

/** Who appears with the center, most shared events first (a node's weight is its number of events here). */
export function partnersOf(g: GraphData): GraphNode[] {
  return g.nodes.filter((n) => n.type !== "event" && n.id !== g.center).sort(byWeight);
}

export interface Topic {
  /** category id; null = event without a category */
  id: number | null;
  events: GraphNode[];
}

/** Events by stored category, largest first; events newest first. `other` keeps only events shared with that party. */
export function topicsOf(g: GraphData, other: string | null, since: string | null): Topic[] {
  const shared = other ? new Set(g.edges.filter((e) => e.target === other).map((e) => e.source)) : null;
  const groups = new Map<number | null, GraphNode[]>();
  for (const n of g.nodes) {
    if (n.type !== "event" || (shared && !shared.has(n.id))) continue;
    if (since && (!n.date || n.date < since)) continue;
    const k = n.category_id ?? null;
    groups.set(k, [...(groups.get(k) ?? []), n]);
  }
  return [...groups]
    .map(([id, events]) => ({ id, events: events.sort((a, b) => (b.date ?? "").localeCompare(a.date ?? "")) }))
    .sort((a, b) => Number(a.id === null) - Number(b.id === null) || b.events.length - a.events.length || (a.id ?? 0) - (b.id ?? 0));
}
