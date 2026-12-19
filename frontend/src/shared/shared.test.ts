import { describe, expect, it } from "vitest";
import { toSearch } from "./api";
import { EMPTY_FILTERS, toParams } from "./filters";
import { arc, categoryColor, radius } from "./geo";
import en from "./locales/en.json";
import tr from "./locales/tr.json";
import { formatDuration } from "./media";
import { safeHref } from "./url";

function keys(o: object, prefix = ""): string[] {
  return Object.entries(o).flatMap(([k, v]) => (typeof v === "object" && v ? keys(v, `${prefix}${k}.`) : [`${prefix}${k}`]));
}

describe("i18n", () => {
  it("every literal t(\"…\") key used in the code exists (one namespace must not overwrite another)", () => {
    const files = import.meta.glob(["../**/*.tsx", "../**/*.ts", "!../**/*.test.ts"], { query: "?raw", import: "default", eager: true }) as Record<string, string>;
    const known = new Set(keys(tr).map((k) => k.replace(/_(zero|one|two|few|many|other)$/, ""))); // i18next plurals
    const missing: string[] = [];
    for (const [file, src] of Object.entries(files))
      for (const m of src.matchAll(/\bt\(\s*"([a-zA-Z0-9_]+(?:\.[a-zA-Z0-9_]+)+)"\s*[,)]/g))
        if (!known.has(m[1]) && ![...known].some((k) => k.startsWith(`${m[1]}.`))) missing.push(`${file}: ${m[1]}`);
    expect(missing).toEqual([]);
  });
  it("tr and en have identical keys", () => {
    expect(keys(en).sort()).toEqual(keys(tr).sort());
  });
});

describe("filters → query", () => {
  it("omits empty values and repeats arrays", () => {
    const p = toParams({ ...EMPTY_FILTERS, categoryIds: [1, 2], countries: ["TR"], q: "  nato ", dateFrom: "2026-01-01" });
    expect(toSearch(p)).toBe("?date_from=2026-01-01&category_id=1&category_id=2&country=TR&q=nato");
  });
  it("demo data only when explicitly requested", () => {
    expect(toSearch(toParams(EMPTY_FILTERS))).toBe("");
    expect(toSearch(toParams({ ...EMPTY_FILTERS, includeDemo: true }))).toBe("?include_demo=true");
    expect(toSearch(toParams({ ...EMPTY_FILTERS, hasVideo: true }))).toBe("?has_video=true");
  });
});

describe("geo helpers", () => {
  it("arc starts and ends at the endpoints", () => {
    const pts = arc([30, 40], [10, 50], 10);
    expect(pts).toHaveLength(11);
    expect(pts[0]).toEqual([30, 40]);
    expect(pts[10][0]).toBeCloseTo(10);
    expect(pts[10][1]).toBeCloseTo(50);
  });
  it("arc crosses the antimeridian the short way", () => {
    const pts = arc([170, 0], [-170, 0], 4);
    expect(pts[4][0]).toBeCloseTo(190);
  });
  it("radius uses sqrt scale and hides zero", () => {
    expect(radius(0, 10)).toBe(0);
    expect(radius(10, 10)).toBe(26);
    expect(radius(1, 4)).toBeCloseTo(4 + 22 * 0.5);
  });
  it("category colours are stable", () => {
    expect(categoryColor(3)).toBe(categoryColor(3));
    expect(categoryColor(3, "#123456")).toBe("#123456");
  });
});

describe("safeHref", () => {
  it("allows only http(s)", () => {
    expect(safeHref("https://example.org/a")).toBe("https://example.org/a");
    expect(safeHref("javascript:alert(1)")).toBeNull();
    expect(safeHref("data:text/html,x")).toBeNull();
    expect(safeHref("not a url")).toBeNull();
  });
});

describe("video", () => {
  it("formats durations", () => {
    expect(formatDuration(75)).toBe("1:15");
    expect(formatDuration(3725)).toBe("1:02:05");
    expect(formatDuration(0)).toBeNull();
    expect(formatDuration(null)).toBeNull();
  });
});

describe("video embeds", () => {
  it("builds player URLs only from valid ids", async () => {
    const { embedSrc } = await import("../features/events/VideoPlayer");
    expect(embedSrc({ provider: "youtube", id: "AbCdEfGhIj0" })).toBe("https://www.youtube-nocookie.com/embed/AbCdEfGhIj0?autoplay=1&rel=0");
    expect(embedSrc({ provider: "vimeo", id: "12345" })).toBe("https://player.vimeo.com/video/12345?autoplay=1&dnt=1");
    expect(embedSrc({ provider: "youtube", id: "x\" onload=\"" })).toBeNull();
    expect(embedSrc({ provider: "vimeo", id: "1/../evil" })).toBeNull();
  });
});
