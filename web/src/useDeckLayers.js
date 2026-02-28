// Builds the deck.gl layer stack from app state.
//
// Split out of App so the rendering rules — especially the "no data" handling,
// which must never render as viridis-low "safe" — live in one readable place.

import { useMemo } from "react";
import { H3HexagonLayer } from "@deck.gl/geo-layers";
import { GeoJsonLayer, ScatterplotLayer } from "@deck.gl/layers";

import { BASELINE_COLOR, LAYERS, ROUTE_COLOR } from "./constants.js";
import { hexFill } from "./colors.js";

const NO_DATA_FILL = [255, 255, 255, 28];

export function useDeckLayers({ hexes, layer, route, origin, destination }) {
  return useMemo(() => {
    const layers = [];
    const valueOf = (LAYERS.find((l) => l.id === layer) || LAYERS[0]).value;

    if (hexes.length) {
      layers.push(
        new H3HexagonLayer({
          id: "hexes",
          data: hexes,
          getHexagon: (d) => d.h3,
          // null/NaN layer value = "no data" (e.g. crime in Stanley Park /
          // Musqueam, or a stale payload missing a new field) — grey, never
          // viridis-low "safe", and never a layer-killing exception.
          getFillColor: (d) => {
            const v = valueOf(d);
            return v == null || Number.isNaN(v) ? NO_DATA_FILL : hexFill(v);
          },
          updateTriggers: { getFillColor: layer },
          getLineColor: [255, 255, 255, 20],
          lineWidthMinPixels: 0.5,
          extruded: false,
          pickable: true,
          stroked: true,
          filled: true,
        })
      );
    }

    if (route) {
      layers.push(
        new GeoJsonLayer({
          id: "baseline",
          data: route.baseline,
          getLineColor: BASELINE_COLOR,
          getLineWidth: 3,
          lineWidthUnits: "pixels",
          lineJointRounded: true,
        }),
        new GeoJsonLayer({
          id: "route",
          data: route.route,
          getLineColor: ROUTE_COLOR,
          getLineWidth: 5,
          lineWidthUnits: "pixels",
          lineJointRounded: true,
        })
      );
    }

    const markers = [];
    if (origin) markers.push({ position: [origin[1], origin[0]], kind: "A" });
    if (destination) markers.push({ position: [destination[1], destination[0]], kind: "B" });
    if (markers.length) {
      layers.push(
        new ScatterplotLayer({
          id: "endpoints",
          data: markers,
          getPosition: (d) => d.position,
          getFillColor: (d) => (d.kind === "A" ? [232, 236, 241, 255] : ROUTE_COLOR),
          getLineColor: [12, 14, 18, 255],
          lineWidthMinPixels: 2,
          stroked: true,
          getRadius: 7,
          radiusUnits: "pixels",
        })
      );
    }

    return layers;
  }, [hexes, layer, route, origin, destination]);
}
