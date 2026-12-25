import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import type { FeatureCollection, Geometry } from "geojson";
import { type GeoJSONSource, Map as MLMap, type MapLayerMouseEvent, NavigationControl, Popup } from "maplibre-gl";
import { useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { Link } from "react-router-dom";
import { firstLabelLayer, mapStyle, useBasemap } from "../features/map/basemap";
import { api } from "../shared/api";
import { useBoundaries, useCan, useCategories } from "../shared/hooks";
import { useLocalized } from "../shared/i18n";
import { Badge, Button, ErrorBox, Loading, Panel } from "../shared/ui";

type Counts = { total: number; safety: number; by_category: Record<string, number> };
type AreaRef = { id: number; name: string };
type Summary = {
  area: { id: number; level: number; name: string; country_iso2: string | null; parent: AreaRef | null };
  days: number;
  windows: Record<string, Counts>;
  events: {
    id: string;
    title: string;
    title_tr: string | null;
    title_en: string | null;
    category: string | null;
    date: string | null;
    place_name: string;
  }[];
  neighbours: ({ id: number; name: string; country_iso2: string | null } & Counts)[];
  note: string;
  attribution: string;
};
type SearchResult = {
  places: { geonameid: number; name: string; country_iso2: string | null; population: number; admin1: AreaRef | null; admin2: AreaRef | null }[];
  areas: { id: number; level: number; name: string; country_iso2: string | null; parent: string | null }[];
};
type Zone = {
  id: string;
  name: string;
  kind: "area" | "radius";
  area: { id: number; level: number; name: string; country_iso2: string | null } | null;
  place: { geonameid: number; name: string; country_iso2: string | null } | null;
  radius_km: number | null;
  is_active: boolean;
  hits: number;
  geometry: Geometry | null; // the zone itself (outline or circle), drawn on the map
  bbox: [number, number, number, number] | null;
};
type Focus = { bbox: [number, number, number, number]; n: number };
const useZones = () => useQuery({ queryKey: ["watch-zones"], queryFn: () => api<Zone[]>("/safety/watch-zones") });

const DAYS = [7, 30, 90];

type AiSummary = {
  pending: boolean;
  error: string | null;
  outdated: boolean;
  summary: {
    id: string;
    sentences: { text: string; refs: string[]; event_ids: string[] }[];
    model_version: string | null;
    created_at: string | null;
  } | null;
};

/**
 * Personal safety view: where security-related events (conflict, humanitarian crisis, exercises) were REPORTED,
 * per province / district. Never positions of forces or launch points; recent conflict events only as areas.
 */
export function SafetyPage() {
  const { t } = useTranslation();
  const [level, setLevel] = useState<1 | 2>(1);
  const [days, setDays] = useState(30);
  const [areaId, setAreaId] = useState<number | null>(null);
  const [focus, setFocus] = useState<Focus | null>(null);

  const layer = useQuery({
    queryKey: ["safety-danger", level, days],
    queryFn: () => api<FeatureCollection>("/safety/danger", { params: { level, days } }),
  });

  return (
    <div className="grid gap-3 p-3 lg:grid-cols-[minmax(0,1fr)_420px]">
      <div className="flex min-w-0 flex-col gap-3">
        <div className="rounded border border-amber-800/70 bg-amber-950/30 px-3 py-2 text-xs leading-5 text-amber-200">
          {t("safety.disclaimer")}
        </div>
        <Panel
          title={t("safety.layerTitle")}
          actions={
            <div className="flex items-center gap-2 text-xs">
              <select className="input w-32 py-0.5" value={level} onChange={(e) => setLevel(Number(e.target.value) as 1 | 2)} aria-label={t("safety.level")}>
                <option value={1}>{t("safety.level1")}</option>
                <option value={2}>{t("safety.level2")}</option>
              </select>
              <select className="input w-32 py-0.5" value={days} onChange={(e) => setDays(Number(e.target.value))} aria-label={t("safety.days")}>
                {DAYS.map((d) => (
                  <option key={d} value={d}>
                    {t("safety.lastDays", { count: d })}
                  </option>
                ))}
              </select>
            </div>
          }
        >
          {layer.error ? <ErrorBox error={layer.error} /> : <SafetyMap data={layer.data} onPick={setAreaId} focus={focus} />}
          <p className="mt-2 text-xs text-slate-400">{t("safety.layerNote")}</p>
        </Panel>
        {areaId != null && <TripSummary areaId={areaId} onPick={setAreaId} />}
      </div>
      <div className="flex flex-col gap-3">
        <TripSearch onPick={setAreaId} />
        <WatchZones onFocus={(bbox) => setFocus((f) => ({ bbox, n: (f?.n ?? 0) + 1 }))} />
      </div>
    </div>
  );
}

function SafetyMap({ data, onPick, focus }: { data: FeatureCollection | undefined; onPick: (id: number) => void; focus: Focus | null }) {
  const { t } = useTranslation();
  const zones = useZones();
  const boundaries = useBoundaries();
  const loc = useLocalized();
  const withBase = useBasemap().data;
  const container = useRef<HTMLDivElement>(null);
  const mapRef = useRef<MLMap | null>(null);
  const [ready, setReady] = useState(false);
  const [failed, setFailed] = useState(false);
  const pick = useRef(onPick);
  pick.current = onPick;

  useEffect(() => {
    if (!container.current || withBase === undefined) return;
    setReady(false);
    let map: MLMap;
    try {
      map = new MLMap({
        container: container.current,
        style: mapStyle(withBase, loc.lang),
        center: [30, 32],
        zoom: 2.2,
        minZoom: 1,
        maxZoom: 9,
        renderWorldCopies: false,
        attributionControl: { compact: true, customAttribution: "Natural Earth · geoBoundaries (CC BY 4.0) · GeoNames (CC BY 4.0)" }, // OSM credit comes with the basemap source
      });
    } catch {
      setFailed(true);
      return;
    }
    map.addControl(new NavigationControl({ showCompass: false }), "top-right");
    map.on("load", () => {
      const before = withBase ? firstLabelLayer(map.getStyle()) : undefined;
      map.addSource("countries", { type: "geojson", data: { type: "FeatureCollection", features: [] } });
      if (!withBase) map.addLayer({ id: "country-fill", type: "fill", source: "countries", paint: { "fill-color": "#f3f0e8" } });
      map.addLayer({ id: "country-line", type: "line", source: "countries", paint: { "line-color": "#9a9489", "line-width": 0.5 } }, before);
      map.addSource("danger", { type: "geojson", data: { type: "FeatureCollection", features: [] } });
      map.addLayer({
        id: "danger-fill",
        type: "fill",
        source: "danger",
        paint: {
          "fill-color": ["step", ["get", "events"], "#fcd34d", 2, "#fb923c", 5, "#ef4444", 10, "#b91c1c"],
          "fill-opacity": 0.6,
        },
      }, before);
      map.addLayer({ id: "danger-line", type: "line", source: "danger", paint: { "line-color": "#991b1b", "line-width": 0.7 } }, before);
      // the user's own watch zones, over the danger layer so they are visible where it is coloured too
      map.addSource("zones", { type: "geojson", data: { type: "FeatureCollection", features: [] } });
      map.addLayer({
        id: "zone-fill",
        type: "fill",
        source: "zones",
        paint: { "fill-color": "#2563eb", "fill-opacity": ["case", ["get", "active"], 0.12, 0.04] },
      });
      map.addLayer({
        id: "zone-line",
        type: "line",
        source: "zones",
        paint: { "line-color": "#1d4ed8", "line-width": 2, "line-dasharray": [2, 1.5], "line-opacity": ["case", ["get", "active"], 1, 0.4] },
      });
      const popup = new Popup({ closeButton: false, closeOnClick: false, offset: 8 });
      map.on("mousemove", "danger-fill", (e: MapLayerMouseEvent) => {
        const p = e.features?.[0]?.properties;
        if (!p) return;
        map.getCanvas().style.cursor = "pointer";
        const el = document.createElement("div");
        el.className = "text-xs leading-5";
        const head = document.createElement("div");
        head.className = "font-semibold";
        head.textContent = `${p.name} (${p.country_iso2 ?? "—"})`; // textContent: never HTML
        const body = document.createElement("div");
        body.textContent = t("safety.events", { count: Number(p.events) });
        const last = document.createElement("div");
        last.className = "text-slate-500";
        last.textContent = `${t("safety.lastEvent")}: ${p.last_date ?? "—"}`;
        el.append(head, body, last);
        popup.setLngLat(e.lngLat).setDOMContent(el).addTo(map);
      });
      map.on("mouseleave", "danger-fill", () => {
        map.getCanvas().style.cursor = "";
        popup.remove();
      });
      map.on("click", "danger-fill", (e: MapLayerMouseEvent) => {
        const id = Number(e.features?.[0]?.properties?.area_id);
        if (id) pick.current(id);
      });
      setReady(true);
    });
    mapRef.current = map;
    return () => {
      map.remove();
      mapRef.current = null;
    };
  }, [t, withBase, loc.lang]);

  useEffect(() => {
    if (ready && boundaries.data) (mapRef.current?.getSource("countries") as GeoJSONSource | undefined)?.setData(boundaries.data as FeatureCollection);
  }, [ready, boundaries.data]);
  useEffect(() => {
    if (ready) (mapRef.current?.getSource("danger") as GeoJSONSource | undefined)?.setData(data ?? { type: "FeatureCollection", features: [] });
  }, [ready, data]);
  useEffect(() => {
    if (!ready) return;
    (mapRef.current?.getSource("zones") as GeoJSONSource | undefined)?.setData({
      type: "FeatureCollection",
      features: (zones.data ?? [])
        .filter((z) => z.geometry)
        .map((z) => ({ type: "Feature", properties: { id: z.id, name: z.name, active: z.is_active }, geometry: z.geometry! })),
    });
  }, [ready, zones.data]);
  useEffect(() => {
    if (!ready || !focus) return;
    const [w, s, e, n] = focus.bbox;
    mapRef.current?.fitBounds([[w, s], [e, n]], { padding: 60, maxZoom: 9 });
  }, [ready, focus]);

  if (failed) return <p className="text-sm text-amber-300">{t("map.webglError")}</p>;
  return (
    <div className="relative">
      <div ref={container} className="h-[460px] w-full rounded" data-testid="safety-map" />
      <div className="absolute bottom-2 left-2 rounded bg-slate-950/85 px-2 py-1 text-[11px] text-slate-300">
        {[
          ["#fcd34d", "1"],
          ["#fb923c", "2–4"],
          ["#ef4444", "5–9"],
          ["#b91c1c", "10+"],
        ].map(([c, l]) => (
          <span key={l} className="mr-2 inline-flex items-center gap-1">
            <span className="inline-block h-2.5 w-2.5 rounded-sm" style={{ background: c }} />
            {l}
          </span>
        ))}
        <span className="text-slate-500">{t("safety.legend")}</span>
        <span className="ml-2 inline-flex items-center gap-1">
          <span className="inline-block h-0 w-4 border-t-2 border-dashed border-[#1d4ed8]" />
          {t("safety.zoneLegend")}
        </span>
      </div>
    </div>
  );
}

function useCategoryName() {
  const cats = useCategories();
  const loc = useLocalized();
  return (slug: string | null) => {
    const c = cats.data?.find((x) => x.slug === slug);
    return c ? loc.name(c) : (slug ?? "—");
  };
}

/** AI restatement of the listed reports (app/ai/area_summary.py). Every sentence links back to its events. */
function AreaAiSummary({ areaId, eventIds }: { areaId: number; eventIds: string[] }) {
  const { t, i18n } = useTranslation();
  const canAsk = useCan("assistant:use");
  const qc = useQueryClient();
  const key = ["safety-area-summary", areaId];
  const url = `/safety/areas/${areaId}/summary`;
  const q = useQuery({
    queryKey: key,
    queryFn: () => api<AiSummary>(url),
    refetchInterval: (query) => (query.state.data?.pending ? 3000 : false),
  });
  const ask = useMutation({
    mutationFn: () => api<AiSummary>(url, { method: "POST" }),
    onSuccess: (d) => qc.setQueryData(key, d),
  });
  const d = q.data;
  const busy = d?.pending || ask.isPending;
  const button = (label: string) =>
    canAsk && eventIds.length > 0 && !busy ? (
      <Button onClick={() => ask.mutate()}>{label}</Button>
    ) : null;
  return (
    <section className="mb-3 rounded border border-sky-900/60 bg-sky-950/20 p-2" data-testid="area-ai-summary">
      <div className="mb-1 flex items-center gap-2">
        <h3 className="flex-1 text-xs font-semibold uppercase text-sky-300">{t("safety.aiTitle")}</h3>
        {d?.summary && (d.outdated || d.error) ? button(t("safety.aiRefresh")) : null}
      </div>
      {q.error && <ErrorBox error={q.error} />}
      {ask.error && <ErrorBox error={ask.error} />}
      {d?.summary ? (
        <>
          <ul className="space-y-1 text-sm leading-6 text-slate-100">
            {d.summary.sentences.map((s, i) => (
              <li key={i}>
                {s.text}
                {s.event_ids.map((id) => {
                  const n = eventIds.indexOf(id);
                  return (
                    <Link key={id} to={`/events/${id}`} className="ml-1 align-super text-[10px] text-sky-400 hover:underline">
                      [{n >= 0 ? n + 1 : "↗"}]
                    </Link>
                  );
                })}
              </li>
            ))}
          </ul>
          <p className="mt-1 text-[11px] text-slate-500">
            {d.summary.model_version}
            {d.summary.created_at ? ` · ${new Date(d.summary.created_at).toLocaleString(i18n.language)}` : ""}
            {d.outdated ? ` · ${t("safety.aiOutdated")}` : ""}
          </p>
        </>
      ) : busy ? null : eventIds.length === 0 ? (
        <p className="text-xs text-slate-400">{t("safety.aiNoEvents")}</p>
      ) : (
        button(t("safety.aiMake")) ?? <p className="text-xs text-slate-400">{t("safety.aiNone")}</p>
      )}
      {busy && <p className="text-xs text-sky-300">{t("safety.aiPending")}</p>}
      {d?.error && !busy && <p className="text-xs text-amber-300">{t(`safety.aiError.${d.error}`, t("safety.aiError.other"))}</p>}
      <p className="mt-1 text-[11px] text-slate-500">{t("safety.aiNote")}</p>
    </section>
  );
}

function TripSummary({ areaId, onPick }: { areaId: number; onPick: (id: number) => void }) {
  const { t } = useTranslation();
  const loc = useLocalized();
  const catName = useCategoryName();
  const q = useQuery({ queryKey: ["safety-area", areaId], queryFn: () => api<Summary>(`/safety/areas/${areaId}`, { params: { days: 90 } }) });
  if (q.isLoading) return <Loading />;
  if (q.error || !q.data) return <ErrorBox error={q.error} />;
  const s = q.data;
  const cats = Object.entries(s.windows["90"].by_category).sort((a, b) => b[1] - a[1]);
  return (
    <Panel title={`${t("safety.tripTitle")}: ${s.area.name}`}>
      <div className="mb-2 text-xs text-slate-400">
        {s.area.level === 1 ? t("safety.level1") : t("safety.level2")}
        {s.area.parent ? ` · ${s.area.parent.name}` : ""} · {s.area.country_iso2 ?? "—"}
      </div>
      <table className="mb-3 w-full text-sm" data-testid="trip-windows">
        <thead className="text-xs text-slate-400">
          <tr>
            <th className="text-left font-normal">{t("safety.period")}</th>
            <th className="text-right font-normal">{t("safety.safetyEvents")}</th>
            <th className="text-right font-normal">{t("safety.allEvents")}</th>
          </tr>
        </thead>
        <tbody>
          {["7", "30", "90"].map((w) => (
            <tr key={w} className="border-t border-slate-800">
              <td>{t("safety.lastDays", { count: Number(w) })}</td>
              <td className="text-right font-semibold">{s.windows[w].safety}</td>
              <td className="text-right text-slate-400">{s.windows[w].total}</td>
            </tr>
          ))}
        </tbody>
      </table>
      {cats.length > 0 && (
        <div className="mb-3 flex flex-wrap gap-1">
          {cats.map(([slug, n]) => (
            <Badge key={slug} className="bg-slate-800 text-slate-200">
              {catName(slug)}: {n}
            </Badge>
          ))}
        </div>
      )}
      <AreaAiSummary areaId={areaId} eventIds={s.events.map((e) => e.id)} />
      <h3 className="mb-1 text-xs font-semibold uppercase text-slate-400">{t("safety.recent")}</h3>
      {s.events.length === 0 ? (
        <p className="mb-3 text-sm text-slate-400">{t("safety.noEvents")}</p>
      ) : (
        <ul className="mb-3 space-y-1 text-sm">
          {s.events.map((e) => (
            <li key={e.id}>
              <span className="mr-2 text-xs text-slate-500">{e.date ?? "—"}</span>
              <Link className="text-slate-100 hover:underline" to={`/events/${e.id}`}>
                {loc.title(e)}
              </Link>
              <span className="ml-2 text-xs text-slate-500">
                {catName(e.category)} · {e.place_name}
              </span>
            </li>
          ))}
        </ul>
      )}
      {s.neighbours.length > 0 && (
        <>
          <h3 className="mb-1 text-xs font-semibold uppercase text-slate-400">{t("safety.neighbours")}</h3>
          <div className="flex flex-wrap gap-1 text-xs">
            {s.neighbours.slice(0, 16).map((n) => (
              <button
                key={n.id}
                className={`rounded border px-2 py-0.5 ${n.safety ? "border-rose-700 text-rose-200" : "border-slate-700 text-slate-400"}`}
                onClick={() => onPick(n.id)}
              >
                {n.name} {n.safety ? `· ${n.safety}` : ""}
              </button>
            ))}
          </div>
        </>
      )}
      <p className="mt-3 text-xs text-slate-500">{t("safety.disclaimerShort")}</p>
    </Panel>
  );
}

function TripSearch({ onPick }: { onPick: (id: number) => void }) {
  const { t } = useTranslation();
  const qc = useQueryClient();
  const [q, setQ] = useState("");
  const [radius, setRadius] = useState(25);
  const [term, setTerm] = useState("");
  useEffect(() => {
    const h = setTimeout(() => setTerm(q.trim()), 300);
    return () => clearTimeout(h);
  }, [q]);
  const res = useQuery({
    queryKey: ["safety-search", term],
    queryFn: () => api<SearchResult>("/safety/search", { params: { q: term } }),
    enabled: term.length >= 2,
  });
  const watch = useMutation({
    mutationFn: (body: Record<string, unknown>) => api<Zone>("/safety/watch-zones", { method: "POST", body }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["watch-zones"] }),
  });
  return (
    <Panel title={t("safety.searchTitle")}>
      <input className="input mb-2 w-full" placeholder={t("safety.searchPlaceholder")} value={q} onChange={(e) => setQ(e.target.value)} aria-label={t("safety.searchTitle")} />
      <label className="mb-2 flex items-center gap-2 text-xs text-slate-400">
        {t("safety.radius")}
        <input className="input w-20 py-0.5" type="number" min={1} max={200} value={radius} onChange={(e) => setRadius(Math.min(200, Math.max(1, Number(e.target.value) || 1)))} />
        km
      </label>
      {watch.error && <ErrorBox error={watch.error} />}
      {res.isFetching && <Loading />}
      {res.data && (
        <ul className="space-y-1 text-sm" data-testid="search-results">
          {res.data.areas.map((a) => (
            <li key={`a${a.id}`} className="flex items-center gap-2">
              <span className="flex-1">
                {a.name} <span className="text-xs text-slate-500">· {a.level === 1 ? t("safety.level1") : t("safety.level2")}{a.parent ? ` · ${a.parent}` : ""} · {a.country_iso2 ?? "—"}</span>
              </span>
              <button className="text-xs text-sky-400 hover:underline" onClick={() => onPick(a.id)}>
                {t("safety.check")}
              </button>
              <button className="text-xs text-amber-300 hover:underline" onClick={() => watch.mutate({ name: a.name, area_id: a.id })}>
                {t("safety.watch")}
              </button>
            </li>
          ))}
          {res.data.places.map((p) => {
            const area = p.admin2 ?? p.admin1;
            return (
              <li key={`p${p.geonameid}`} className="flex items-center gap-2">
                <span className="flex-1">
                  {p.name} <span className="text-xs text-slate-500">· {[p.admin2?.name, p.admin1?.name, p.country_iso2].filter(Boolean).join(" · ")}</span>
                </span>
                {area && (
                  <button className="text-xs text-sky-400 hover:underline" onClick={() => onPick(area.id)}>
                    {t("safety.check")}
                  </button>
                )}
                <button
                  className="text-xs text-amber-300 hover:underline"
                  onClick={() => watch.mutate({ name: `${p.name} +${radius} km`, place_id: p.geonameid, radius_km: radius })}
                >
                  {t("safety.watch")}
                </button>
              </li>
            );
          })}
          {res.data.areas.length + res.data.places.length === 0 && <li className="text-slate-400">{t("safety.noResults")}</li>}
        </ul>
      )}
    </Panel>
  );
}

/** Local state so the box follows the click immediately; the server value wins when it arrives. */
function ActiveToggle({ zone, onChange }: { zone: Zone; onChange: (v: boolean) => void }) {
  const { t } = useTranslation();
  const [on, setOn] = useState(zone.is_active);
  useEffect(() => setOn(zone.is_active), [zone.is_active]);
  return (
    <input
      type="checkbox"
      checked={on}
      onChange={(e) => {
        setOn(e.target.checked);
        onChange(e.target.checked);
      }}
      aria-label={t("safety.active")}
    />
  );
}

function WatchZones({ onFocus }: { onFocus: (bbox: [number, number, number, number]) => void }) {
  const { t } = useTranslation();
  const qc = useQueryClient();
  const zones = useZones();
  const refresh = () => qc.invalidateQueries({ queryKey: ["watch-zones"] });
  const patch = useMutation({
    mutationFn: ({ id, is_active }: { id: string; is_active: boolean }) => api(`/safety/watch-zones/${id}`, { method: "PATCH", body: { is_active } }),
    // optimistic: the checkbox follows the click at once; the list is re-read from the server afterwards
    onMutate: ({ id, is_active }) => qc.setQueryData<Zone[]>(["watch-zones"], (zs) => zs?.map((z) => (z.id === id ? { ...z, is_active } : z))),
    onSettled: refresh,
  });
  const del = useMutation({ mutationFn: (id: string) => api(`/safety/watch-zones/${id}`, { method: "DELETE" }), onSuccess: refresh });
  return (
    <Panel title={t("safety.zonesTitle")}>
      <p className="mb-2 text-xs text-slate-400">{t("safety.zonesHelp")}</p>
      {zones.error && <ErrorBox error={zones.error} />}
      <ul className="space-y-1 text-sm" data-testid="watch-zones">
        {(zones.data ?? []).map((z) => (
          <li key={z.id} className="flex items-center gap-2">
            <ActiveToggle zone={z} onChange={(is_active) => patch.mutate({ id: z.id, is_active })} />
            <span className="flex-1">
              {z.bbox ? (
                <button type="button" className="text-left hover:underline" title={t("safety.showOnMap")} onClick={() => onFocus(z.bbox!)}>
                  {z.name}
                </button>
              ) : (
                z.name
              )}{" "}
              <span className="text-xs text-slate-500">
                · {z.area ? z.area.name : `${z.place?.name} ${z.radius_km} km`} · {t("safety.hits", { count: z.hits })}
              </span>
            </span>
            <Button variant="danger" onClick={() => del.mutate(z.id)}>
              {t("safety.delete")}
            </Button>
          </li>
        ))}
        {zones.data?.length === 0 && <li className="text-slate-400">{t("safety.noZones")}</li>}
      </ul>
    </Panel>
  );
}
