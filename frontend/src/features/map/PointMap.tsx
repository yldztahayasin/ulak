import type { FeatureCollection } from "geojson";
import { type GeoJSONSource, LngLatBounds, Map as MLMap, Marker, NavigationControl } from "maplibre-gl";
import { useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { useBoundaries } from "../../shared/hooks";
import { useLocalized } from "../../shared/i18n";
import { firstLabelLayer, mapStyle, useBasemap } from "./basemap";
import "./MapView"; // sets the same-origin MapLibre worker

export type MapPoint = { kind: "camera" | "city"; lat: number; lon: number; label: string };
type Corner = [number, number];
/** Image corners on the ground as [lon, lat]: top left, top right, bottom right, bottom left. */
export type Footprint = [Corner, Corner, Corner, Corner];

/** Small map of a few points, separate from the event map. Camera position: solid; a town's general point: hollow.
 *  `area`: ground found for a satellite image, drawn as an outline with the image laid over the map. */
export function PointMap({ points, area, image }: { points: MapPoint[]; area?: Footprint | null; image?: string | null }) {
  const { t } = useTranslation();
  const { lang } = useLocalized();
  const container = useRef<HTMLDivElement>(null);
  const mapRef = useRef<MLMap | null>(null);
  const [ready, setReady] = useState(false);
  const [failed, setFailed] = useState(false);
  const withBase = useBasemap().data; // undefined until known, so the map is built once
  const boundaries = useBoundaries();

  useEffect(() => {
    if (!container.current || withBase === undefined) return;
    let map: MLMap;
    try {
      map = new MLMap({
        container: container.current,
        style: mapStyle(withBase, lang),
        center: [30, 30],
        zoom: 1,
        maxZoom: 16,
        renderWorldCopies: false,
        attributionControl: { compact: true, customAttribution: "Natural Earth (public domain) · GeoNames (CC BY 4.0)" },
      });
    } catch (err) {
      console.warn("map init failed", err);
      setFailed(true);
      return;
    }
    map.on("error", (ev) => console.warn("map error", ev.error));
    map.addControl(new NavigationControl({ showCompass: false }), "top-right");
    map.on("load", () => {
      const before = withBase ? firstLabelLayer(map.getStyle()) : undefined;
      map.addSource("countries", { type: "geojson", data: { type: "FeatureCollection", features: [] } });
      if (!withBase) map.addLayer({ id: "country-fill", type: "fill", source: "countries", paint: { "fill-color": "#f3f0e8" } });
      map.addLayer({ id: "country-line", type: "line", source: "countries", paint: { "line-color": "#9a9489", "line-width": 0.5 } }, before);
      setReady(true);
    });
    mapRef.current = map;
    return () => {
      setReady(false);
      map.remove();
      mapRef.current = null;
    };
  }, [withBase, lang]);

  useEffect(() => {
    if (ready && boundaries.data) (mapRef.current?.getSource("countries") as GeoJSONSource).setData(boundaries.data as FeatureCollection);
  }, [ready, boundaries.data]);

  const key = JSON.stringify(points);
  useEffect(() => {
    const map = mapRef.current;
    if (!ready || !map) return;
    const markers = points.map((p) => {
      const el = document.createElement("div");
      el.title = p.label;
      el.dataset.testid = `point-${p.kind}`;
      el.className = p.kind === "camera" ? "h-4 w-4 rounded-full border-2 border-white bg-violet-600 shadow" : "h-4 w-4 rounded-full border-[3px] border-amber-600 bg-white/40";
      return new Marker({ element: el }).setLngLat([p.lon, p.lat]).addTo(map);
    });
    if (points.length) {
      // zoom no closer than the best point allows: a street view of a town's general point would mislead
      const camera = points.some((p) => p.kind === "camera");
      const bounds = new LngLatBounds();
      points.filter((p) => !camera || p.kind === "camera").forEach((p) => bounds.extend([p.lon, p.lat]));
      map.fitBounds(bounds, { padding: 60, maxZoom: camera ? 13 : 6, animate: false });
    } else map.jumpTo({ center: [30, 30], zoom: 1 });
    return () => markers.forEach((m) => m.remove());
    // eslint-disable-next-line react-hooks/exhaustive-deps -- compared by content, the list is rebuilt on every poll
  }, [ready, key]);

  const areaKey = JSON.stringify(area ?? null);
  useEffect(() => {
    const map = mapRef.current;
    if (!ready || !map || !area) return;
    const ring = [...area, area[0]];
    map.addSource("area", { type: "geojson", data: { type: "Feature", properties: {}, geometry: { type: "Polygon", coordinates: [ring] } } });
    map.addLayer({ id: "area-line", type: "line", source: "area", paint: { "line-color": "#7c3aed", "line-width": 2 } });
    // a canvas, not an "image" source: MapLibre would fetch() the blob URL, which the CSP (connect-src) forbids
    let gone = false;
    const im = new Image();
    im.onload = () => {
      if (gone || mapRef.current !== map) return;
      const canvas = document.createElement("canvas");
      canvas.width = im.naturalWidth;
      canvas.height = im.naturalHeight;
      canvas.getContext("2d")?.drawImage(im, 0, 0);
      map.addSource("area-image", { type: "canvas", canvas, animate: false, coordinates: area });
      map.addLayer({ id: "area-image", type: "raster", source: "area-image", paint: { "raster-opacity": 0.7 } }, "area-line");
    };
    if (image) im.src = image;
    const bounds = new LngLatBounds();
    ring.forEach((c) => bounds.extend(c));
    map.fitBounds(bounds, { padding: 60, animate: false });
    return () => {
      gone = true;
      if (mapRef.current !== map) return; // the map itself is gone
      for (const id of ["area-line", "area-image"]) if (map.getLayer(id)) map.removeLayer(id);
      for (const id of ["area", "area-image"]) if (map.getSource(id)) map.removeSource(id);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps -- compared by content, as above
  }, [ready, areaKey, image]);

  return (
    <div className="relative h-96">
      {/* sized, not absolute: MapLibre's own CSS sets position: relative on this element */}
      <div ref={container} className="h-full w-full" data-testid="point-map" />
      {(failed || (!points.length && !area)) && (
        <div className="absolute top-2 left-2 rounded bg-slate-900/90 px-2 py-1 text-xs text-slate-300">{t(failed ? "imageGeo.mapError" : "imageGeo.noPoints")}</div>
      )}
    </div>
  );
}
