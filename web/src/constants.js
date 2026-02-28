// Shared, static configuration for the map UI.

export const VANCOUVER = { longitude: -123.114, latitude: 49.262, zoom: 12.2 };

// CARTO dark basemap (free, no key) — muted so the viridis heatmap reads on top.
export const BASEMAP_STYLE = {
  version: 8,
  sources: {
    carto: {
      type: "raster",
      tiles: [
        "https://a.basemaps.cartocdn.com/dark_nolabels/{z}/{x}/{y}.png",
        "https://b.basemaps.cartocdn.com/dark_nolabels/{z}/{x}/{y}.png",
      ],
      tileSize: 256,
      attribution: "© OpenStreetMap contributors © CARTO",
    },
    "carto-labels": {
      type: "raster",
      tiles: ["https://a.basemaps.cartocdn.com/dark_only_labels/{z}/{x}/{y}.png"],
      tileSize: 256,
    },
  },
  layers: [
    { id: "bg", type: "background", paint: { "background-color": "#0b0e12" } },
    { id: "carto", type: "raster", source: "carto" },
    // Labels drawn above deck layers would be ideal, but keeping them under the
    // heatmap is fine and simpler; deck overlay sits on top.
    { id: "carto-labels", type: "raster", source: "carto-labels" },
  ],
};

// Inspectable layers (PRD §8). Each maps a hex to a [0,1] value where higher =
// more concerning, so one viridis ramp reads consistently across all of them.
export const LAYERS = [
  { id: "composite", label: "Composite danger", value: (h) => h.danger },
  { id: "crime", label: "Violent crime", value: (h) => h.raw.crime_pct },
  { id: "collision", label: "Pedestrian collisions", value: (h) => h.raw.collision_pct },
  { id: "dark", label: "Darkness (unlit)", value: (h) => 1 - h.raw.lighting_pct },
  // "Eyes" = max(open-late venues, transit frequency at this hour) — so this
  // layer changes with the time slider as night buses thin out.
  { id: "empty", label: "Emptiness (no venues/transit)", value: (h) => 1 - h.raw.eyes_pct },
];

// Default composite weights (mirror core/config.py). The dev panel edits these.
export const DEFAULT_WEIGHTS = { crime: 0.4, dark: 0.25, empty: 0.2, collision: 0.15 };

export const WEIGHT_LABELS = {
  crime: "Crime",
  dark: "Darkness",
  empty: "Emptiness",
  collision: "Collision",
};

// Route colours, kept here so the map layers and the legend can never drift.
export const ROUTE_COLOR = [255, 106, 61, 255];
export const BASELINE_COLOR = [200, 205, 212, 150];
export const ROUTE_CSS = "#ff6a3d";
export const BASELINE_CSS = "#c8cdd4";

// One-tap demo: Kerrisdale -> Strathcona (best measured trade-off: ~1% longer
// for ~11% lower exposure, day and night), so a visitor sees the core mechanic
// without hunting for it.
export const DEMO = {
  origin: [49.234, -123.155],
  destination: [49.279, -123.088],
  alpha: 3.0,
  center: [-123.122, 49.2565],
  zoom: 12.4,
};
