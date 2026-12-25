import type { FeatureCollection } from "geojson";
import {
  type GeoJSONSource,
  Map as MLMap,
  type MapLayerMouseEvent,
  NavigationControl,
  Popup,
  setWorkerUrl,
  type StyleSpecification,
} from "maplibre-gl";
// The worker is bundled by Vite as a same-origin ES module (satisfies CSP worker-src 'self', works offline).
import workerUrl from "maplibre-gl/dist/maplibre-gl-worker.mjs?worker&url";

setWorkerUrl(workerUrl);
import { useEffect, useMemo, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { useFilters } from "../../shared/filters";
import { arc, radius, type LonLat } from "../../shared/geo";
import { useNavigate } from "react-router-dom";
import { useBoundaries, useCountryAgg, useMapAreas, useMapPlaces, useRelations } from "../../shared/hooks";
import { useLocalized } from "../../shared/i18n";
import { firstLabelLayer, mapStyle, useBasemap } from "./basemap";

/**
 * Offline-capable map: the only basemap is our own country boundary dataset, so no third-party tile server
 * sees the user's IP or viewport. Data is country-level; markers sit on the dataset's label point.
 */
const STYLE: StyleSpecification = {
  version: 8,
  sources: {},
  // ocean: light blue-grey, clearly different from land so the world outline is visible even where there is no data
  layers: [{ id: "bg", type: "background", paint: { "background-color": "#dbe4ea" } }],
};

/** Latitude/longitude lines every 30 degrees (generated locally, no external data). */
function graticule(): FeatureCollection {
  const features: FeatureCollection["features"] = [];
  for (let lon = -180; lon <= 180; lon += 30)
    features.push({ type: "Feature", properties: {}, geometry: { type: "LineString", coordinates: Array.from({ length: 33 }, (_, i) => [lon, -80 + i * 5]) } });
  for (let lat = -60; lat <= 60; lat += 30)
    features.push({ type: "Feature", properties: { equator: lat === 0 }, geometry: { type: "LineString", coordinates: Array.from({ length: 73 }, (_, i) => [-180 + i * 5, lat]) } });
  return { type: "FeatureCollection", features };
}

/** Red "new" pill drawn on a canvas: as an icon it needs no glyph files, so it also works without the basemap. */
function newBadge(text: string): { image: ImageData; ratio: number } | null {
  const ratio = 2;
  const ctx = document.createElement("canvas").getContext("2d");
  if (!ctx) return null;
  const font = `700 ${9 * ratio}px system-ui, sans-serif`;
  ctx.font = font;
  const w = Math.ceil(ctx.measureText(text).width) + 10 * ratio;
  const h = 15 * ratio;
  ctx.canvas.width = w; // resizing resets the context, so the font is set again
  ctx.canvas.height = h;
  ctx.font = font;
  ctx.beginPath();
  ctx.roundRect(ratio / 2, ratio / 2, w - ratio, h - ratio, 4 * ratio);
  ctx.fillStyle = "#dc2626";
  ctx.fill();
  ctx.lineWidth = ratio;
  ctx.strokeStyle = "#ffffff";
  ctx.stroke();
  ctx.fillStyle = "#ffffff";
  ctx.textAlign = "center";
  ctx.textBaseline = "middle";
  ctx.fillText(text, w / 2, h / 2 + ratio / 2);
  return { image: ctx.getImageData(0, 0, w, h), ratio };
}

type LayerKey = "fill" | "bubbles" | "areas" | "places" | "relations" | "badges";
const LAYER_KEYS: LayerKey[] = ["fill", "bubbles", "areas", "places", "relations", "badges"];
// bubbles repeat what the country colour already says and links are the busiest layer: both start off
const DEFAULT_LAYERS: Record<LayerKey, boolean> = { fill: true, bubbles: false, areas: true, places: true, relations: false, badges: true };
const LAYER_STORE = "haberci.map.layers.v1";
const LAYER_LABEL: Record<LayerKey, string> = {
  fill: "map.countryFill",
  bubbles: "map.bubbles",
  areas: "map.areas",
  places: "map.places",
  relations: "map.relations",
  badges: "map.badges",
};
const HOME = { center: [30, 30] as [number, number], zoom: 1.6 };

function loadLayers(): Record<LayerKey, boolean> {
  const out = { ...DEFAULT_LAYERS };
  try {
    const saved = JSON.parse(localStorage.getItem(LAYER_STORE) ?? "{}") as Record<string, unknown>;
    LAYER_KEYS.forEach((k) => {
      if (typeof saved[k] === "boolean") out[k] = saved[k] as boolean;
    });
  } catch {
    /* unreadable storage: defaults */
  }
  return out;
}

const FILL_COLOR = [
  "interpolate", ["linear"], ["coalesce", ["feature-state", "share"], 0],
  0, "#f3f0e8", 0.01, "#bae6fd", 0.3, "#38bdf8", 1, "#0369a1",
] as const;

export function MapView() {
  const { t } = useTranslation();
  const loc = useLocalized();
  const container = useRef<HTMLDivElement>(null);
  const mapRef = useRef<MLMap | null>(null);
  const [ready, setReady] = useState(false);
  const basemap = useBasemap();
  const withBase = basemap.data; // undefined until known: the map waits so it is built once
  const [mapError, setMapError] = useState<string | null>(null);
  const [layers, setLayers] = useState(loadLayers);
  const [layersOpen, setLayersOpen] = useState(true);
  const [fullscreen, setFullscreen] = useState(false);
  const shell = useRef<HTMLDivElement>(null);
  const showRelations = layers.relations;
  const setLayer = (k: LayerKey, on: boolean) =>
    setLayers((prev) => {
      const next = { ...prev, [k]: on };
      try {
        localStorage.setItem(LAYER_STORE, JSON.stringify(next));
      } catch {
        /* private mode: keep it for this visit only */
      }
      return next;
    });
  const [zoom, setZoom] = useState(1.6);
  const areaLevel: 1 | 2 = zoom >= 4.5 ? 2 : 1;
  const places = useMapPlaces();
  const areas = useMapAreas(areaLevel);
  const navigate = useNavigate();
  const boundaries = useBoundaries();
  const agg = useCountryAgg();
  const relations = useRelations(showRelations);
  const selected = useFilters((s) => s.countries);
  const toggle = useFilters((s) => s.toggle);

  const labels = useMemo(() => {
    const m = new Map<string, { label: LonLat; name_tr: string; name_en: string }>();
    (boundaries.data as FeatureCollection | undefined)?.features.forEach((f) => {
      const p = f.properties as { iso2: string; label: LonLat; name_tr: string; name_en: string };
      m.set(p.iso2, p);
    });
    return m;
  }, [boundaries.data]);

  useEffect(() => {
    if (!container.current || withBase === undefined) return;
    setReady(false);
    let map: MLMap;
    try {
      map = new MLMap({
      container: container.current,
      style: withBase ? mapStyle(true, loc.lang) : STYLE,
      center: HOME.center,
      zoom: HOME.zoom,
      minZoom: 1,
      maxZoom: 9,
      renderWorldCopies: false,
      attributionControl: { compact: true, customAttribution: "Natural Earth (public domain) · geoBoundaries (CC BY 4.0) · GeoNames (CC BY 4.0)" }, // OSM credit comes with the basemap source
    });
    } catch (err) {
      // most often: WebGL unavailable (hardware acceleration off, remote desktop, old GPU driver)
      console.warn("map init failed", err);
      setMapError("webgl");
      return;
    }
    map.on("error", (ev) => console.warn("map error", ev.error));
    map.addControl(new NavigationControl({ showCompass: false }), "top-right");
    map.on("load", () => {
      // with the basemap our fills/lines sit under its labels; without it there is nothing to sit under
      const before = withBase ? firstLabelLayer(map.getStyle()) : undefined;
      map.addSource("graticule", { type: "geojson", data: withBase ? { type: "FeatureCollection", features: [] } : graticule() });
      map.addLayer({
        id: "graticule",
        type: "line",
        source: "graticule",
        paint: { "line-color": ["case", ["boolean", ["get", "equator"], false], "#a9b8c4", "#c3cfd8"], "line-width": 0.6 },
      });
      map.addSource("countries", { type: "geojson", data: { type: "FeatureCollection", features: [] }, promoteId: "iso2" });
      map.addSource("bubbles", { type: "geojson", data: { type: "FeatureCollection", features: [] } });
      map.addSource("links", { type: "geojson", data: { type: "FeatureCollection", features: [] } });
      map.addLayer({
        id: "country-fill",
        type: "fill",
        source: "countries",
        paint: {
          "fill-color": FILL_COLOR as unknown as string,
          // over the basemap only countries with events are tinted, so land, water and names stay visible
          "fill-opacity": withBase ? ["case", [">", ["coalesce", ["feature-state", "share"], 0], 0], 0.5, 0] : 1,
        },
      }, before);
      map.addLayer({
        id: "country-line",
        type: "line",
        source: "countries",
        paint: {
          "line-color": ["case", ["boolean", ["feature-state", "selected"], false], "#141311", "#9a9489"],
          "line-width": ["case", ["boolean", ["feature-state", "selected"], false], 2, 0.5],
        },
      }, before);
      map.addSource("areas", { type: "geojson", data: { type: "FeatureCollection", features: [] } });
      map.addLayer({
        id: "area-fill",
        type: "fill",
        source: "areas",
        paint: {
          "fill-color": ["interpolate", ["linear"], ["get", "share"], 0, "#fdba74", 1, "#ea580c"],
          "fill-opacity": ["interpolate", ["linear"], ["get", "share"], 0, 0.25, 1, 0.6],
        },
      }, before);
      map.addLayer({ id: "area-line", type: "line", source: "areas", paint: { "line-color": "#c2410c", "line-width": 0.6, "line-opacity": 0.7 } }, before);
      map.addLayer({
        id: "links",
        type: "line",
        source: "links",
        layout: { "line-cap": "round" },
        paint: { "line-color": "#d97706", "line-opacity": 0.6, "line-width": ["get", "w"] },
      }, before);
      map.addLayer({
        id: "bubbles",
        type: "circle",
        source: "bubbles",
        maxzoom: 5, // zoomed in, provinces and event sites take over
        paint: {
          "circle-radius": ["get", "r"],
          "circle-color": ["case", [">", ["get", "disputed"], 0], "#e11d48", "#0284c7"],
          "circle-opacity": 0.3,
          "circle-stroke-color": ["case", [">", ["get", "disputed"], 0], "#be123c", "#0369a1"],
          "circle-stroke-width": 1.2,
        },
      });
      // event sites (populated-place points); clustered so dense areas stay readable without text glyphs
      map.addSource("places", { type: "geojson", data: { type: "FeatureCollection", features: [] }, cluster: true, clusterRadius: 30, clusterMaxZoom: 8,
        clusterProperties: { new_count: ["+", ["case", ["boolean", ["get", "is_new"], false], 1, 0]] } });
      map.addLayer({
        id: "place-clusters",
        type: "circle",
        source: "places",
        filter: ["has", "point_count"],
        paint: {
          "circle-color": "#fbbf24",
          "circle-opacity": 0.75,
          "circle-radius": ["interpolate", ["linear"], ["get", "point_count"], 2, 7, 20, 13, 200, 20],
          "circle-stroke-color": "#78350f",
          "circle-stroke-width": 1,
        },
      });
      map.addLayer({
        id: "place-points",
        type: "circle",
        source: "places",
        filter: ["!", ["has", "point_count"]],
        paint: { "circle-color": "#fde68a", "circle-radius": 4.5, "circle-stroke-color": "#78350f", "circle-stroke-width": 1.2 },
      });
      const badge = newBadge(t("map.new"));
      if (badge) {
        map.addImage("new-badge", badge.image, { pixelRatio: badge.ratio });
        // countries: crowded badges give way to each other and come back when zooming in
        map.addLayer({
          id: "country-new",
          type: "symbol",
          source: "bubbles",
          maxzoom: 5,
          filter: [">", ["get", "new_events"], 0],
          layout: { "icon-image": "new-badge", "icon-anchor": "bottom", "icon-offset": [0, -5], "icon-padding": 0, "symbol-sort-key": ["-", 0, ["get", "new_events"]] },
        });
        map.addLayer({
          id: "place-new",
          type: "symbol",
          source: "places",
          filter: ["any", ["boolean", ["get", "is_new"], false], [">", ["coalesce", ["get", "new_count"], 0], 0]],
          layout: { "icon-image": "new-badge", "icon-anchor": "bottom-left", "icon-offset": [3, -3], "icon-allow-overlap": true },
        });
      }
      map.on("zoomend", () => setZoom(map.getZoom()));
      setReady(true);
    });
    mapRef.current = map;
    return () => {
      map.remove();
      mapRef.current = null;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps -- rebuilt only when the style itself changes
  }, [withBase, loc.lang]);

  // Boundaries
  useEffect(() => {
    const map = mapRef.current;
    if (!ready || !map || !boundaries.data) return;
    (map.getSource("countries") as GeoJSONSource).setData(boundaries.data);
  }, [ready, boundaries.data]);

  // Choropleth share + bubbles
  useEffect(() => {
    const map = mapRef.current;
    if (!ready || !map || !agg.data || !boundaries.data) return;
    const rows = agg.data.countries;
    const max = Math.max(1, ...rows.map((r) => r.events));
    map.removeFeatureState({ source: "countries" });
    rows.forEach((r) => map.setFeatureState({ source: "countries", id: r.iso2 }, { share: r.events / max }));
    selected.forEach((iso) => map.setFeatureState({ source: "countries", id: iso }, { selected: true }));
    (map.getSource("bubbles") as GeoJSONSource).setData({
      type: "FeatureCollection",
      features: rows
        .filter((r) => labels.has(r.iso2))
        .map((r) => ({
          type: "Feature",
          properties: { iso2: r.iso2, events: r.events, corroborated: r.corroborated, disputed: r.disputed, new_events: r.new_events, r: radius(r.events, max) },
          geometry: { type: "Point", coordinates: labels.get(r.iso2)!.label },
        })),
    });
  }, [ready, agg.data, boundaries.data, labels, selected]);

  // Province / district density and event-site points
  useEffect(() => {
    const map = mapRef.current;
    if (!ready || !map) return;
    const fc = areas.data?.features ?? [];
    const max = Math.max(1, ...fc.map((f) => Number(f.properties?.events ?? 0)));
    (map.getSource("areas") as GeoJSONSource).setData({
      type: "FeatureCollection",
      features: fc.map((f) => ({ ...f, properties: { ...f.properties, share: Number(f.properties?.events ?? 0) / max } })),
    });
    (map.getSource("places") as GeoJSONSource).setData({
      type: "FeatureCollection",
      features: places.data?.features ?? [],
    });
  }, [ready, areas.data, places.data]);

  // Layer visibility (the country fill stays rendered for hover/click; only its tint goes)
  useEffect(() => {
    const map = mapRef.current;
    if (!ready || !map) return;
    const vis = (on: boolean) => (on ? "visible" : "none");
    const set = (id: string, on: boolean) => map.getLayer(id) && map.setLayoutProperty(id, "visibility", vis(on));
    set("bubbles", layers.bubbles);
    set("country-new", layers.badges && layers.bubbles);
    set("area-fill", layers.areas);
    set("area-line", layers.areas);
    set("place-clusters", layers.places);
    set("place-points", layers.places);
    set("place-new", layers.places && layers.badges);
    set("links", layers.relations);
    map.setPaintProperty("country-fill", "fill-color", layers.fill ? (FILL_COLOR as unknown as string) : "#f3f0e8");
    map.setPaintProperty(
      "country-fill",
      "fill-opacity",
      withBase ? (layers.fill ? ["case", [">", ["coalesce", ["feature-state", "share"], 0], 0], 0.5, 0] : 0) : 1,
    );
  }, [ready, layers, withBase]);

  useEffect(() => {
    const onChange = () => setFullscreen(document.fullscreenElement === shell.current && !!shell.current);
    document.addEventListener("fullscreenchange", onChange);
    return () => document.removeEventListener("fullscreenchange", onChange);
  }, []);
  const toggleFullscreen = () => {
    if (document.fullscreenElement) void document.exitFullscreen();
    else void shell.current?.requestFullscreen?.().catch((err) => console.warn("fullscreen refused", err));
  };
  const resetView = () => mapRef.current?.easeTo({ center: HOME.center, zoom: HOME.zoom });

  useEffect(() => {
    const map = mapRef.current;
    if (!ready || !map) return;
    const popup = new Popup({ closeButton: false, closeOnClick: false, offset: 8 });
    const onMove = (e: MapLayerMouseEvent) => {
      const p = e.features?.[0]?.properties;
      if (!p) return;
      map.getCanvas().style.cursor = "pointer";
      const el = document.createElement("div");
      el.className = "max-w-xs text-xs leading-5";
      const head = document.createElement("div");
      head.className = "font-semibold";
      head.textContent = String(p.name ?? ""); // textContent: never inject HTML
      el.appendChild(head);
      if (p.is_new) {
        const fresh = document.createElement("div");
        fresh.className = "font-semibold text-red-600";
        fresh.textContent = t("map.new");
        el.appendChild(fresh);
      }
      const title = document.createElement("div");
      title.textContent = String(loc.title({ title: String(p.title ?? ""), title_tr: (p.title_tr as string | undefined) ?? null, title_en: (p.title_en as string | undefined) ?? null }) ?? "");
      el.appendChild(title);
      const hint = document.createElement("div");
      hint.className = "text-slate-500";
      hint.textContent = `${t("loc.cityNote")} ${t("map.openEvent")} →`;
      el.appendChild(hint);
      popup.setLngLat(e.lngLat).setDOMContent(el).addTo(map);
    };
    const onLeave = () => {
      map.getCanvas().style.cursor = "";
      popup.remove();
    };
    const onClick = (e: MapLayerMouseEvent) => {
      const id = e.features?.[0]?.properties?.event_id as string | undefined;
      if (id) navigate(`/events/${id}`);
    };
    const onCluster = (e: MapLayerMouseEvent) => map.easeTo({ center: e.lngLat, zoom: Math.min(map.getZoom() + 2, 9) });
    map.on("mousemove", "place-points", onMove);
    map.on("mouseleave", "place-points", onLeave);
    map.on("click", "place-points", onClick);
    map.on("click", "place-clusters", onCluster);
    return () => {
      map.off("mousemove", "place-points", onMove);
      map.off("mouseleave", "place-points", onLeave);
      map.off("click", "place-points", onClick);
      map.off("click", "place-clusters", onCluster);
      popup.remove();
    };
  }, [ready, loc, t, navigate]);

  // Co-occurrence links
  useEffect(() => {
    const map = mapRef.current;
    if (!ready || !map) return;
    const rels = showRelations ? (relations.data?.relations ?? []) : [];
    const max = Math.max(1, ...rels.map((r) => r.events));
    (map.getSource("links") as GeoJSONSource).setData({
      type: "FeatureCollection",
      features: rels
        .filter((r) => labels.has(r.a) && labels.has(r.b))
        .map((r) => ({
          type: "Feature",
          properties: { w: 0.8 + 3.5 * (r.events / max), events: r.events },
          geometry: { type: "LineString", coordinates: arc(labels.get(r.a)!.label, labels.get(r.b)!.label) },
        })),
    });
  }, [ready, relations.data, showRelations, labels]);

  // Interaction: hover popup + click to filter by country
  useEffect(() => {
    const map = mapRef.current;
    if (!ready || !map) return;
    const popup = new Popup({ closeButton: false, closeOnClick: false, offset: 8 });
    const counts = new Map((agg.data?.countries ?? []).map((c) => [c.iso2, c]));
    const onMove = (e: MapLayerMouseEvent) => {
      const iso = e.features?.[0]?.properties?.iso2 as string | undefined;
      if (!iso) return;
      map.getCanvas().style.cursor = "pointer";
      const c = counts.get(iso);
      const name = loc.name(labels.get(iso));
      const el = document.createElement("div");
      el.className = "text-xs leading-5";
      const title = document.createElement("div");
      title.className = "font-semibold";
      title.textContent = name; // textContent: never inject HTML
      el.appendChild(title);
      const lines = c
        ? [t("map.events", { count: c.events }), t("map.corroborated", { count: c.corroborated }), t("map.disputed", { count: c.disputed })]
        : [t("map.events", { count: 0 })];
      if (c?.new_events) lines.push(t("map.newEvents", { count: c.new_events }));
      lines.forEach((l) => {
        const d = document.createElement("div");
        d.textContent = l;
        el.appendChild(d);
      });
      popup.setLngLat(e.lngLat).setDOMContent(el).addTo(map);
    };
    const onLeave = () => {
      map.getCanvas().style.cursor = "";
      popup.remove();
    };
    const onClick = (e: MapLayerMouseEvent) => {
      const iso = e.features?.[0]?.properties?.iso2 as string | undefined;
      if (iso) toggle("countries", iso);
    };
    map.on("mousemove", "country-fill", onMove);
    map.on("mouseleave", "country-fill", onLeave);
    map.on("click", "country-fill", onClick);
    return () => {
      map.off("mousemove", "country-fill", onMove);
      map.off("mouseleave", "country-fill", onLeave);
      map.off("click", "country-fill", onClick);
      popup.remove();
    };
  }, [ready, agg.data, labels, loc, t, toggle]);

  return (
    <div ref={shell} className={`flex h-full w-full flex-col overflow-hidden border border-slate-800 bg-slate-950 ${fullscreen ? "" : "rounded-lg"}`}>
      <div className="relative min-h-0 flex-1">
        <div ref={container} className="h-full w-full" />
        {(mapError || boundaries.error || (boundaries.isLoading && !mapError)) && (
          <div className="absolute inset-0 flex items-center justify-center p-6 text-center text-sm">
            {mapError ? (
              <div className="max-w-md rounded bg-slate-950/90 p-4 text-amber-300">{t("map.webglError")}</div>
            ) : boundaries.error ? (
              <div className="max-w-md rounded bg-slate-950/90 p-4 text-rose-300">{t("map.boundariesError")}</div>
            ) : (
              <div className="text-slate-500">{t("common.loading")}</div>
            )}
          </div>
        )}
        <div className="absolute top-2 left-2 flex flex-col items-start gap-1" data-testid="map-layers">
          <div className="flex gap-1">
            <button
              type="button"
              className="rounded bg-slate-950/85 px-2 py-1 text-xs text-slate-200 hover:bg-slate-800"
              aria-expanded={layersOpen}
              onClick={() => setLayersOpen((o) => !o)}
            >
              {t("map.layers")} {layersOpen ? "▴" : "▾"}
            </button>
            <button
              type="button"
              className="rounded bg-slate-950/85 px-2 py-1 text-xs text-slate-200 hover:bg-slate-800"
              onClick={toggleFullscreen}
              title={t(fullscreen ? "map.exitFullscreen" : "map.fullscreen")}
            >
              {fullscreen ? "⤡" : "⛶"} {t(fullscreen ? "map.exitFullscreen" : "map.fullscreen")}
            </button>
            <button
              type="button"
              className="rounded bg-slate-950/85 px-2 py-1 text-xs text-slate-200 hover:bg-slate-800"
              onClick={resetView}
            >
              {t("map.resetView")}
            </button>
          </div>
          {layersOpen && (
            <div className="flex flex-col gap-0.5 rounded bg-slate-950/85 px-2 py-1">
              {LAYER_KEYS.map((k) => (
                <label key={k} className="flex items-center gap-2 text-xs text-slate-300">
                  <input type="checkbox" checked={layers[k]} onChange={(e) => setLayer(k, e.target.checked)} />
                  {t(LAYER_LABEL[k])}
                </label>
              ))}
            </div>
          )}
        </div>
      </div>
      {/* legend below the map (not over it), so it never collides with the attribution or the data */}
      <div className="shrink-0 space-y-0.5 border-t border-slate-800 bg-slate-900 px-2 py-1.5 text-[11px] leading-4 text-slate-400" data-testid="map-legend">
        <div>
          <span className="mr-1 rounded bg-[#dc2626] px-1 text-[9px] font-bold text-white">{t("map.new")}</span>
          {t("map.newNote", { hours: agg.data?.new_window_hours ?? 24 })}
        </div>
        <div>{t("map.precision")}</div>
        {!!agg.data?.conflict_delay_days && <div>{t("map.conflictDelay", { days: agg.data.conflict_delay_days })}</div>}
        <div>{t("map.boundaries")}</div>
        {showRelations && <div className="text-amber-400">{t("map.relationNote")}</div>}
      </div>
    </div>
  );
}
