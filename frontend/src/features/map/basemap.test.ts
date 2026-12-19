import { describe, expect, it } from "vitest";

// node test environment: the style only needs window.location.origin
(globalThis as unknown as { window: unknown }).window ??= { location: { origin: "http://127.0.0.1:8090" } };
import { firstLabelLayer, mapStyle } from "./basemap";

describe("basemap style", () => {
  it("falls back to a plain background when the basemap is not installed", () => {
    const s = mapStyle(false, "tr");
    expect(s.sources).toEqual({});
    expect(s.glyphs).toBeUndefined();
  });

  it("uses only our own origin for tiles, glyphs and sprites", () => {
    const s = mapStyle(true, "tr");
    const origin = window.location.origin;
    expect(s.glyphs!.startsWith(`${origin}/basemap/assets/fonts/`)).toBe(true);
    expect(String(s.sprite).startsWith(`${origin}/basemap/assets/sprites/`)).toBe(true);
    const src = s.sources.protomaps as { url: string; attribution: string };
    expect(src.url).toBe(`pmtiles://${origin}/basemap/world.pmtiles`);
    expect(src.attribution).toMatch(/OpenStreetMap/);
    expect(JSON.stringify(s)).not.toMatch(/https?:\/\/(?!localhost|127\.0\.0\.1)[a-z]/i);
    expect(firstLabelLayer(s)).toBeTruthy();
  });
});
