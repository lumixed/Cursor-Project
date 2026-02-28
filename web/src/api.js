// Thin API client.
//
// In development Vite proxies /api -> the FastAPI server, so the default empty
// base works. For a deployment where the frontend and API are on different
// origins, set VITE_API_BASE (e.g. https://api.example.com) at build time.

const BASE = (import.meta.env?.VITE_API_BASE ?? "").replace(/\/$/, "");

const url = (path) => `${BASE}${path}`;

export async function fetchHexes(hour, weights) {
  const qs = new URLSearchParams({ hour });
  if (weights) {
    qs.set("w_crime", weights.crime);
    qs.set("w_dark", weights.dark);
    qs.set("w_empty", weights.empty);
    qs.set("w_collision", weights.collision);
  }
  const res = await fetch(url(`/api/hexes?${qs}`));
  if (!res.ok) throw new Error(`/api/hexes ${res.status}`);
  return res.json();
}

export async function fetchRoute({ origin, destination, alpha, hour, weights }) {
  const res = await fetch(url("/api/route"), {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ origin, destination, alpha, hour, weights }),
  });
  if (!res.ok) {
    const detail = await res.json().catch(() => ({}));
    throw new Error(detail.detail || `/api/route ${res.status}`);
  }
  return res.json();
}

// Geocode within Vancouver via OSM Nominatim (best-effort; click-to-place is
// the primary input). Bounded to the city so results stay local.
export async function geocode(query) {
  const vbox = "-123.28,49.32,-123.02,49.19"; // left,top,right,bottom
  const endpoint =
    `https://nominatim.openstreetmap.org/search?format=json&limit=1` +
    `&viewbox=${vbox}&bounded=1&q=${encodeURIComponent(query + ", Vancouver, BC")}`;
  const res = await fetch(endpoint, { headers: { "Accept-Language": "en" } });
  if (!res.ok) throw new Error(`geocode ${res.status}`);
  const hits = await res.json();
  if (!hits.length) throw new Error("no match in Vancouver");
  return [parseFloat(hits[0].lat), parseFloat(hits[0].lon)];
}
