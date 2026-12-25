/** WGS84 latitude/longitude -> MGRS text. Same place in another notation: `digits` per axis must fit how well the
 *  point is known (5 = 1 m, 4 = 10 m, 2 = 1 km). MGRS squares are truncated, not rounded. */

const BANDS = "CDEFGHJKLMNPQRSTUVWX";
const COLUMNS = ["ABCDEFGH", "JKLMNPQR", "STUVWXYZ"];
const ROWS = "ABCDEFGHJKLMNPQRSTUV";

function utmZone(lat: number, lon: number): number {
  if (lat >= 56 && lat < 64 && lon >= 3 && lon < 12) return 32; // south-west Norway
  if (lat >= 72 && lon >= 0 && lon < 42) return lon < 9 ? 31 : lon < 21 ? 33 : lon < 33 ? 35 : 37; // Svalbard
  return Math.min(60, Math.floor((lon + 180) / 6) + 1);
}

/** Transverse Mercator, Krüger series to n^4 (well below 1 mm inside a zone). */
export function toUtm(lat: number, lon: number): { zone: number; easting: number; northing: number } {
  const zone = utmZone(lat, lon);
  const f = 1 / 298.257223563;
  const n = f / (2 - f);
  const A = (6378137 / (1 + n)) * (1 + n ** 2 / 4 + n ** 4 / 64);
  const alpha = [
    n / 2 - (2 * n ** 2) / 3 + (5 * n ** 3) / 16 + (41 * n ** 4) / 180,
    (13 * n ** 2) / 48 - (3 * n ** 3) / 5 + (557 * n ** 4) / 1440,
    (61 * n ** 3) / 240 - (103 * n ** 4) / 140,
    (49561 * n ** 4) / 161280,
  ];
  const e = Math.sqrt(f * (2 - f));
  const phi = (lat * Math.PI) / 180;
  const lam = ((lon - (zone * 6 - 183)) * Math.PI) / 180;
  const t = Math.sinh(Math.atanh(Math.sin(phi)) - e * Math.atanh(e * Math.sin(phi)));
  const xi = Math.atan2(t, Math.cos(lam));
  const eta = Math.asinh(Math.sin(lam) / Math.hypot(t, Math.cos(lam)));
  let x = eta;
  let y = xi;
  alpha.forEach((a, i) => {
    const k = 2 * (i + 1);
    x += a * Math.cos(k * xi) * Math.sinh(k * eta);
    y += a * Math.sin(k * xi) * Math.cosh(k * eta);
  });
  return { zone, easting: 500000 + 0.9996 * A * x, northing: 0.9996 * A * y + (lat < 0 ? 10000000 : 0) };
}

/** null outside 80°S–84°N: the poles use another grid (UPS). */
export function toMgrs(lat: number, lon: number, digits: 1 | 2 | 3 | 4 | 5): string | null {
  if (!(lat >= -80 && lat <= 84 && lon >= -180 && lon <= 180)) return null;
  const { zone, easting, northing } = toUtm(lat, lon);
  const band = BANDS[Math.min(19, Math.floor((lat + 80) / 8))];
  const col = COLUMNS[(zone - 1) % 3][Math.floor(easting / 100000) - 1];
  const row = ROWS[(Math.floor(northing / 100000) + (zone % 2 ? 0 : 5)) % 20];
  const part = (m: number) => String(Math.floor(m % 100000)).padStart(5, "0").slice(0, digits);
  return `${zone}${band} ${col}${row} ${part(easting)} ${part(northing)}`;
}
