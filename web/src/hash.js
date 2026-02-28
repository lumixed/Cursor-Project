// Shareable URL state: #o=lat,lng&d=lat,lng&a=1.5&h=21&l=crime
//
// Any comparison can be sent as a link, and opening it cold restores the
// points, both sliders, and the inspected layer. Kept free of React so it can
// be unit-tested directly.

import { LAYERS } from "./constants.js";

const ALPHA_MIN = 0;
const ALPHA_MAX = 3;

function parsePoint(raw) {
  const parts = (raw || "").split(",").map(Number);
  return parts.length === 2 && parts.every(Number.isFinite) ? parts : null;
}

const clamp = (v, lo, hi) => Math.min(hi, Math.max(lo, v));

/** Parse a location hash (defaults to the current one) into route state. */
export function parseHash(hash = window.location.hash) {
  const params = new URLSearchParams(hash.replace(/^#/, ""));
  const alpha = parseFloat(params.get("a"));
  const hour = parseInt(params.get("h"), 10);
  const layer = params.get("l");

  return {
    origin: parsePoint(params.get("o")),
    destination: parsePoint(params.get("d")),
    alpha: Number.isFinite(alpha) ? clamp(alpha, ALPHA_MIN, ALPHA_MAX) : null,
    hour: Number.isFinite(hour) ? clamp(hour, 0, 23) : null,
    layer: LAYERS.some((l) => l.id === layer) ? layer : null,
  };
}

/** Serialize route state to a hash string (no leading "#"). */
export function buildHash({ origin, destination, alpha, hour, layer }) {
  const params = new URLSearchParams();
  const f5 = (x) => x.toFixed(5);
  if (origin) params.set("o", `${f5(origin[0])},${f5(origin[1])}`);
  if (destination) params.set("d", `${f5(destination[0])},${f5(destination[1])}`);
  params.set("a", alpha);
  params.set("h", hour);
  if (layer !== "composite") params.set("l", layer);
  return params.toString();
}

/**
 * Mirror state into the URL. Uses replaceState, which never fires hashchange —
 * so the hashchange listener that applies pasted share links cannot loop.
 */
export function writeHash(state) {
  history.replaceState(null, "", `#${buildHash(state)}`);
}
