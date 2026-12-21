
import { layers, namedFlavor } from "@protomaps/basemaps";
import { useQuery } from "@tanstack/react-query";
import { addProtocol, type LayerSpecification, type StyleSpecification } from "maplibre-gl";
import { Protocol } from "pmtiles";

/**
 * Optional world basemap (place names, roads, water) from OUR OWN server:
 * a Protomaps PMTiles extract (OpenStreetMap, ODbL) plus locally hosted
 * fonts and sprites, all under /basemap/ (see OPERATIONS.md).
 *
 * No third-party tile server ever sees the user's IP or viewport.
 * When the file is absent, the maps fall back to the boundary-only style.
 */
export const BASEMAP_URL = "/basemap/world.pmtiles";

export const BASEMAP_ATTRIBUTION =
  "© OpenStreetMap contributors (ODbL) · Protomaps";

let registered = false;

function registerProtocol() {
  if (registered) return;

  addProtocol("pmtiles", new Protocol().tile);

  registered = true;
}

/**
 * Whether the basemap file is installed.
 * Checks our own origin and caches the result for the session.
 */
export function useBasemap() {
  return useQuery({
    queryKey: ["basemap-available"],

    queryFn: async () => {
      try {
        const response = await fetch(BASEMAP_URL, {
          method: "HEAD",
        });

        return response.ok;
      } catch {
        return false;
      }
    },

    staleTime: Infinity,
    retry: false,
  });
}

const OCEAN = "#dbe4ea";

/**
 * Style: our light background, or the Protomaps light flavour
 * in the selected UI language.
 */
export function mapStyle(
  withBasemap: boolean,
  lang: "tr" | "en",
): StyleSpecification {
  if (!withBasemap) {
    return {
      version: 8,
      sources: {},
      layers: [
        {
          id: "bg",
          type: "background",
          paint: {
            "background-color": OCEAN,
          },
        },
      ],
    };
  }

  registerProtocol();

  const origin = window.location.origin;

  return {
    version: 8,

    glyphs: `${origin}/basemap/assets/fonts/{fontstack}/{range}.pbf`,

    sprite: `${origin}/basemap/assets/sprites/light`,

    sources: {
      protomaps: {
        type: "vector",
        url: `pmtiles://${origin}${BASEMAP_URL}`,
        attribution: BASEMAP_ATTRIBUTION,
      },
    },

    layers: layers(
      "protomaps",
      namedFlavor("light"),
      { lang },
    ) as LayerSpecification[],
  };
}

/**
 * Our data layers go below the basemap's labels,
 * so place names stay readable over the choropleths.
 */
export function firstLabelLayer(
  style: StyleSpecification | undefined,
): string | undefined {
  return style?.layers.find((layer) => layer.type === "symbol")?.id;
}
