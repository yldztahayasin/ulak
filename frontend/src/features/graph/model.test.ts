import { describe, expect, it } from "vitest";
import type { GraphData, GraphEdge, GraphNode } from "../../shared/types";
import { partiesOf, partnersOf, strongestLinks, topicsOf } from "./model";

const node = (id: string, weight = 1, extra: Partial<GraphNode> = {}): GraphNode => ({
  id,
  type: id.startsWith("country") ? "country" : id.startsWith("org") ? "organization" : "event",
  label: id,
  weight,
  ...extra,
});
const edge = (source: string, target: string, weight = 1): GraphEdge => ({ source, target, weight, type: "x" });

it("overview draws fewer links but leaves no linked node without one", () => {
  const ids = ["A", "B", "C", "D", "E", "F"].map((x) => `country:${x}`);
  const edges = ids.flatMap((a, i) => ids.slice(i + 1).map((b, j) => edge(a, b, 10 - i - j)));
  const d = strongestLinks({ nodes: [...ids.map((i) => node(i)), node("org:alone")], edges });
  expect(d.edges.length).toBeLessThan(edges.length);
  for (const id of ids) expect(d.edges.some((e) => e.source === id || e.target === id)).toBe(true);
  expect(d.nodes.map((n) => n.id)).not.toContain("org:alone");
});

describe("centered", () => {
  const g = {
    center: "country:TR",
    nodes: [
      node("country:TR", 4),
      node("country:IL", 2),
      node("org:N", 1),
      node("event:1", 1, { category_id: 5, date: "2026-12-01" }),
      node("event:2", 1, { category_id: 5, date: "2026-12-18" }),
      node("event:3", 1, { category_id: 7, date: "2026-12-10" }),
      node("event:4", 1, { date: null }),
    ],
    edges: [
      ...[1, 2, 3, 4].map((i) => edge(`event:${i}`, "country:TR")),
      edge("event:1", "country:IL"),
      edge("event:3", "country:IL"),
      edge("event:3", "org:N"),
    ],
  } as unknown as GraphData;
  const ids = (other: string | null, since: string | null) => topicsOf(g, other, since).map((x) => [x.id, x.events.map((e) => e.id)]);

  it("groups every event by category, newest first, uncategorized last", () => {
    expect(ids(null, null)).toEqual([[5, ["event:2", "event:1"]], [7, ["event:3"]], [null, ["event:4"]]]);
  });
  it("keeps only events shared with the second party", () => {
    expect(ids("country:IL", null)).toEqual([[5, ["event:1"]], [7, ["event:3"]]]);
    expect(ids("country:XX", null)).toEqual([]);
  });
  it("limits by date and leaves out undated events then", () => {
    expect(ids(null, "2026-12-10")).toEqual([[5, ["event:2"]], [7, ["event:3"]]]);
  });
  it("lists parties without the center", () => {
    expect(partiesOf(g, "event:3").map((n) => n.id)).toEqual(["country:IL", "org:N"]);
    expect(partnersOf(g).map((n) => n.id)).toEqual(["country:IL", "org:N"]);
  });
});
