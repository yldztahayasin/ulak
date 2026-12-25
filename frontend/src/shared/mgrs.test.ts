import { describe, expect, it } from "vitest";
import { toMgrs, toUtm } from "./mgrs";

// [lat, lon, zone, easting, northing] computed with PostGIS (PROJ), incl. the Norway/Svalbard zone exceptions
const UTM: [number, number, number, number, number][] = [
  [41.89, 12.51, 33, 293422.19, 4640561.35],
  [37.98, 23.73, 34, 739774.01, 4207112.77],
  [39.93, 32.86, 36, 488037.45, 4419997.33],
  [60.39, 5.32, 32, 297230.22, 6700510.18],
  [78.22, 15.65, 33, 514813.53, 8683004.15],
  [-33.87, 151.21, 56, 334435.71, 6250816.4],
  [-54.8, -68.3, 19, 545000.05, 3927239.38],
  [21.309433, -157.916867, 4, 612340.05, 2356779.97],
  [0.01, 0.01, 31, 167135.73, 1106.82],
  [83.5, -35.2, 25, 472201.93, 9272806.19],
];

describe("mgrs", () => {
  it.each(UTM)("UTM of %f, %f matches PROJ", (lat, lon, zone, easting, northing) => {
    const u = toUtm(lat, lon);
    expect(u.zone).toBe(zone);
    expect(Math.abs(u.easting - easting)).toBeLessThan(0.02);
    expect(Math.abs(u.northing - northing)).toBeLessThan(0.02);
  });

  it("writes grid references at the asked precision, truncated", () => {
    expect(toMgrs(41.89, 12.51, 5)).toBe("33T TG 93422 40561");
    expect(toMgrs(41.89, 12.51, 4)).toBe("33T TG 9342 4056");
    expect(toMgrs(41.89, 12.51, 2)).toBe("33T TG 93 40");
    expect(toMgrs(39.93, 32.86, 4)).toBe("36S VK 8803 1999");
    expect(toMgrs(60.39, 5.32, 4)).toBe("32V KN 9723 0051");
    expect(toMgrs(-33.87, 151.21, 4)).toBe("56H LH 3443 5081");
    expect(toMgrs(21.309433, -157.916867, 4)).toBe("4Q FJ 1234 5677");
    expect(toMgrs(0.01, 0.01, 5)).toBe("31N AA 67135 01106"); // leading zeros kept
  });

  it("has no grid reference at the poles or for invalid input", () => {
    expect(toMgrs(84.5, 10, 4)).toBeNull();
    expect(toMgrs(-81, 10, 4)).toBeNull();
    expect(toMgrs(NaN, 10, 4)).toBeNull();
  });
});
