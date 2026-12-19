/** Pure helpers for map rendering (unit-tested). */

export type LonLat = [number, number];

/**
 * Curved line between two country label points (quadratic Bézier), for drawing co-occurrence links.
 * Crosses the antimeridian the short way.
 */
export function arc(a: LonLat, b: LonLat, steps = 24, bend = 0.2): LonLat[] {
  const [x1, y1] = a;
  let [x2] = b;
  const y2 = b[1];
  if (Math.abs(x2 - x1) > 180) x2 += x2 < x1 ? 360 : -360;
  const mx = (x1 + x2) / 2;
  const my = (y1 + y2) / 2;
  const dx = x2 - x1;
  const dy = y2 - y1;
  const cx = mx - dy * bend;
  const cy = my + dx * bend;
  const pts: LonLat[] = [];
  for (let i = 0; i <= steps; i++) {
    const t = i / steps;
    const u = 1 - t;
    pts.push([u * u * x1 + 2 * u * t * cx + t * t * x2, u * u * y1 + 2 * u * t * cy + t * t * y2]);
  }
  return pts;
}

/** Bubble radius in pixels (sqrt scale so area ~ count). */
export function radius(count: number, max: number, min = 4, maxR = 26): number {
  if (count <= 0 || max <= 0) return 0;
  return min + (maxR - min) * Math.sqrt(count / max);
}

/** Stable colour per category id; falls back to a palette when the category has no colour. */
const PALETTE = ["#0284c7", "#ea580c", "#7c3aed", "#16a34a", "#e11d48", "#ca8a04", "#0d9488", "#db2777", "#78716c"];

export function categoryColor(id: number | null | undefined, explicit?: string | null): string {
  if (explicit) return explicit;
  if (id === null || id === undefined) return "#78716c";
  return PALETTE[id % PALETTE.length];
}
