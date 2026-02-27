import { useEffect, useRef, useState, useCallback } from "react";
import maplibregl from "maplibre-gl";
import "maplibre-gl/dist/maplibre-gl.css";
import { MapboxOverlay } from "@deck.gl/mapbox";
import { H3HexagonLayer } from "@deck.gl/geo-layers";
import { GeoJsonLayer, ScatterplotLayer } from "@deck.gl/layers";
import { fetchHexes, fetchRoute, geocode } from "./api.js";
import { hexFill, viridisGradient } from "./colors.js";

const VANCOUVER = { longitude: -123.114, latitude: 49.262, zoom: 12.2 };

// CARTO dark basemap (free, no key) — muted so the viridis heatmap reads on top.
const BASEMAP_STYLE = {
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
const LAYERS = [
  { id: "composite", label: "Composite danger", value: (h) => h.danger },
  { id: "crime", label: "Violent crime", value: (h) => h.raw.crime_pct },
  { id: "collision", label: "Pedestrian collisions", value: (h) => h.raw.collision_pct },
  { id: "dark", label: "Darkness (unlit)", value: (h) => 1 - h.raw.lighting_pct },
  // "Eyes" = max(open-late venues, transit frequency at this hour) — so this
  // layer changes with the time slider as night buses thin out.
  { id: "empty", label: "Emptiness (no venues/transit)", value: (h) => 1 - h.raw.eyes_pct },
];

const fmtHour = (h) => `${String(h).padStart(2, "0")}:00`;

// Walking time at a typical 4.8 km/h (80 m/min), rounded to whole minutes.
const minutes = (m) => Math.round(m / 80);

// --- Shareable URL state (#o=lat,lng&d=lat,lng&a=1.5&h=21&l=crime) ---------
function parseHash() {
  const p = new URLSearchParams(window.location.hash.slice(1));
  const pt = (s) => {
    const v = (s || "").split(",").map(Number);
    return v.length === 2 && v.every(Number.isFinite) ? v : null;
  };
  const a = parseFloat(p.get("a"));
  const h = parseInt(p.get("h"));
  return {
    origin: pt(p.get("o")),
    destination: pt(p.get("d")),
    alpha: Number.isFinite(a) ? Math.min(3, Math.max(0, a)) : null,
    hour: Number.isFinite(h) ? Math.min(23, Math.max(0, h)) : null,
    layer: LAYERS.some((l) => l.id === p.get("l")) ? p.get("l") : null,
  };
}
const HASH_INIT = parseHash();

function writeHash({ origin, destination, alpha, hour, layer }) {
  const p = new URLSearchParams();
  const f5 = (x) => x.toFixed(5);
  if (origin) p.set("o", `${f5(origin[0])},${f5(origin[1])}`);
  if (destination) p.set("d", `${f5(destination[0])},${f5(destination[1])}`);
  p.set("a", alpha);
  p.set("h", hour);
  if (layer !== "composite") p.set("l", layer);
  history.replaceState(null, "", `#${p}`);
}

// Default composite weights (mirror core/config.py). The dev panel edits these.
const DEFAULT_WEIGHTS = { crime: 0.4, dark: 0.25, empty: 0.2, collision: 0.15 };
const WEIGHT_LABELS = { crime: "Crime", dark: "Darkness", empty: "Emptiness", collision: "Collision" };
const sameWeights = (a, b) =>
  Object.keys(DEFAULT_WEIGHTS).every((k) => Math.abs(a[k] - b[k]) < 1e-6);

export default function App() {
  const mapContainer = useRef(null);
  const mapRef = useRef(null);
  const overlayRef = useRef(null);
  const routeReqId = useRef(0);

  const [hexes, setHexes] = useState([]);
  const [sun, setSun] = useState(null); // {sunrise, sunset, is_night}
  const [layer, setLayer] = useState(HASH_INIT.layer ?? "composite");
  const [hour, setHour] = useState(HASH_INIT.hour ?? 21);
  const [alpha, setAlpha] = useState(HASH_INIT.alpha ?? 1.0);
  const [origin, setOrigin] = useState(HASH_INIT.origin); // [lat, lng]
  const [destination, setDestination] = useState(HASH_INIT.destination);
  const [route, setRoute] = useState(null);
  const [error, setError] = useState(null);
  const [geoText, setGeoText] = useState({ origin: "", destination: "" });
  const [weights, setWeights] = useState(DEFAULT_WEIGHTS);
  const [showWeights, setShowWeights] = useState(false);
  const [showAbout, setShowAbout] = useState(false);

  // Only send overrides to the backend when they differ from the defaults, so
  // the default surface stays cache-friendly.
  const customWeights = sameWeights(weights, DEFAULT_WEIGHTS) ? null : weights;
  const wsum = weights.crime + weights.dark + weights.empty + weights.collision;

  // --- init map once ---
  useEffect(() => {
    const map = new maplibregl.Map({
      container: mapContainer.current,
      style: BASEMAP_STYLE,
      center: [VANCOUVER.longitude, VANCOUVER.latitude],
      zoom: VANCOUVER.zoom,
    });
    map.addControl(new maplibregl.NavigationControl({ showCompass: false }), "bottom-right");

    const overlay = new MapboxOverlay({
      interleaved: false,
      layers: [],
      // Deck's top-level click always yields a coordinate, even over a picked
      // hex, so placement works everywhere (unlike relying on map passthrough).
      onClick: (info) => {
        if (!info.coordinate) return;
        const pt = [info.coordinate[1], info.coordinate[0]]; // [lat, lng]
        const o = originRef.current;
        const d = destinationRef.current;
        if (!o || (o && d)) {
          setOrigin(pt);
          setDestination(null);
          setRoute(null);
        } else {
          setDestination(pt);
        }
      },
      getTooltip: ({ object }) => {
        if (!object || object.crime_count === undefined) return null;
        const f = object.factors;
        const pts = (x) => (x * 100).toFixed(0);
        const bar = (label, v) =>
          `<div style="display:flex;justify-content:space-between;gap:14px">
             <span>${label}</span><span style="font-variant-numeric:tabular-nums">${
               v == null ? "no data" : pts(v)
             }</span></div>`;
        const crimeLine = object.crime_scored
          ? `${object.crime_count.toLocaleString()} violent incidents ·
             ${object.crime_rate_per_1k}/1k residents (2003–now)`
          : `no census population — crime unscored, other factors only`;
        return {
          html: `<b>${object.neighbourhood}</b>
                 <div style="margin:3px 0 7px;font-size:13px">
                   Danger <b>${pts(object.danger)}</b>/100</div>
                 <div style="color:#9aa5b1;margin-bottom:3px">contribution (of 100)</div>
                 ${bar("Crime", f.crime)}
                 ${bar("Darkness", f.dark)}
                 ${bar("Emptiness", f.empty)}
                 ${bar("Collision", f.collision)}
                 <div style="margin-top:6px;color:#9aa5b1">${crimeLine}</div>`,
          className: "deck-tooltip",
        };
      },
    });
    map.addControl(overlay);

    // Keep the canvas sized to its container (MapLibre doesn't observe element
    // resizes on its own — without this the map can render into a stale, tiny
    // rect if the container grows after init).
    const ro = new ResizeObserver(() => map.resize());
    ro.observe(mapContainer.current);

    mapRef.current = map;
    overlayRef.current = overlay;
    return () => {
      ro.disconnect();
      map.remove();
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // Keep refs of origin/destination for the map-click closure (avoids stale state).
  const originRef = useRef(null);
  const destinationRef = useRef(null);
  useEffect(() => {
    originRef.current = origin;
  }, [origin]);
  useEffect(() => {
    destinationRef.current = destination;
  }, [destination]);

  // --- mirror shareable state into the URL hash ---
  useEffect(() => {
    writeHash({ origin, destination, alpha, hour, layer });
  }, [origin, destination, alpha, hour, layer]);

  // Apply a share link pasted into an already-open tab. writeHash uses
  // replaceState, which never fires hashchange, so this can't loop.
  useEffect(() => {
    const onHash = () => {
      const h = parseHash();
      setOrigin(h.origin);
      setDestination(h.destination);
      if (h.alpha != null) setAlpha(h.alpha);
      if (h.hour != null) setHour(h.hour);
      setLayer(h.layer ?? "composite");
    };
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, []);

  // --- fetch hexes when hour or weights change ---
  useEffect(() => {
    fetchHexes(hour, customWeights)
      .then((d) => {
        setHexes(d.hexes);
        setSun({ sunrise: d.sunrise, sunset: d.sunset, is_night: d.is_night });
      })
      .catch((e) => setError(String(e)));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [hour, JSON.stringify(customWeights)]);

  // --- fetch route when inputs are ready (debounced for slider drags) ---
  useEffect(() => {
    if (!origin || !destination) {
      setRoute(null);
      return;
    }
    const id = ++routeReqId.current;
    const t = setTimeout(() => {
      fetchRoute({ origin, destination, alpha, hour, weights: customWeights })
        .then((r) => {
          if (id === routeReqId.current) {
            setRoute(r);
            setError(null);
          }
        })
        .catch((e) => id === routeReqId.current && setError(String(e)));
    }, 120);
    return () => clearTimeout(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [origin, destination, alpha, hour, JSON.stringify(customWeights)]);

  // --- rebuild deck layers on state change ---
  useEffect(() => {
    const overlay = overlayRef.current;
    if (!overlay) return;

    const layers = [];
    const valueOf = (LAYERS.find((l) => l.id === layer) || LAYERS[0]).value;

    if (hexes.length) {
      layers.push(
        new H3HexagonLayer({
          id: "hexes",
          data: hexes,
          getHexagon: (d) => d.h3,
          // null/NaN layer value = "no data" (e.g. crime in Stanley Park/
          // Musqueam, or a stale payload missing a new field) — grey, never
          // viridis-low "safe", and never a layer-killing exception.
          getFillColor: (d) => {
            const v = valueOf(d);
            return v == null || Number.isNaN(v) ? [255, 255, 255, 28] : hexFill(v);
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
          getLineColor: [200, 205, 212, 150],
          getLineWidth: 3,
          lineWidthUnits: "pixels",
          lineJointRounded: true,
        }),
        new GeoJsonLayer({
          id: "route",
          data: route.route,
          getLineColor: [255, 106, 61, 255],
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
          getFillColor: (d) => (d.kind === "A" ? [232, 236, 241, 255] : [255, 106, 61, 255]),
          getLineColor: [12, 14, 18, 255],
          lineWidthMinPixels: 2,
          stroked: true,
          getRadius: 7,
          radiusUnits: "pixels",
        })
      );
    }

    overlay.setProps({ layers });
  }, [hexes, layer, route, origin, destination]);

  // --- geocode handlers ---
  const doGeocode = useCallback(async (which) => {
    const q = geoText[which].trim();
    if (!q) return;
    try {
      const pt = await geocode(q);
      which === "origin" ? setOrigin(pt) : setDestination(pt);
      setError(null);
      mapRef.current?.flyTo({ center: [pt[1], pt[0]], zoom: 13.5 });
    } catch (e) {
      setError(`Geocode: ${e.message}`);
    }
  }, [geoText]);

  const reset = () => {
    setOrigin(null);
    setDestination(null);
    setRoute(null);
    setError(null);
  };

  // One-tap demo: Kerrisdale -> Strathcona (best measured trade-off: ~1%
  // longer for ~11% lower exposure, day and night), so a visitor sees the
  // core mechanic without hunting for it.
  const demo = (demoHour) => {
    setOrigin([49.234, -123.155]);
    setDestination([49.279, -123.088]);
    setAlpha(3.0);
    setHour(demoHour);
    setLayer("composite");
    mapRef.current?.flyTo({ center: [-123.122, 49.2565], zoom: 12.4 });
  };

  const s = route?.stats;

  return (
    <>
      <div id="map" ref={mapContainer} />

      <div className="panel">
        <h1>Safe Route Vancouver</h1>
        <div className="sub">
          Trade a little distance for a lower-exposure walk. Click the map to set{" "}
          <b>A</b> then <b>B</b> — or try{" "}
          <button className="linkbtn" onClick={() => demo(14)}>a 2pm walk</button> vs{" "}
          <button className="linkbtn" onClick={() => demo(2)}>the same walk at 2am</button>.{" "}
          <button className="linkbtn" onClick={() => setShowAbout(true)}>
            How the model works →
          </button>
        </div>

        {/* geocode inputs */}
        {["origin", "destination"].map((which) => (
          <div className="geocode" key={which}>
            <input
              placeholder={which === "origin" ? "Start address…" : "Destination address…"}
              value={geoText[which]}
              onChange={(e) => setGeoText((g) => ({ ...g, [which]: e.target.value }))}
              onKeyDown={(e) => e.key === "Enter" && doGeocode(which)}
            />
            <button onClick={() => doGeocode(which)}>Set</button>
          </div>
        ))}

        {/* stat line */}
        {s && (
          <div className="stats">
            <div className="headline">
              <b className="cost">
                {s.length_delta_pct > 0
                  ? `${s.length_delta_pct}% longer${
                      minutes(s.length_m) > minutes(s.baseline_length_m)
                        ? ` (+${minutes(s.length_m) - minutes(s.baseline_length_m)} min)`
                        : ""
                    }`
                  : "same distance"}
              </b>
              {" · "}
              <b>{s.danger_delta_pct < 0 ? `${Math.abs(s.danger_delta_pct)}% lower exposure` : "no safer route found"}</b>
            </div>
            <div className="grid">
              <span>Distance</span>
              <span className="n">
                {(s.length_m / 1000).toFixed(2)} km · ~{minutes(s.length_m)} min
              </span>
              <span>Shortest</span>
              <span className="n">
                {(s.baseline_length_m / 1000).toFixed(2)} km · ~{minutes(s.baseline_length_m)} min
              </span>
              <span>Mean danger</span>
              <span className="n">{(s.mean_danger * 100).toFixed(0)}/100</span>
              <span>Shortest danger</span>
              <span className="n">{(s.baseline_mean_danger * 100).toFixed(0)}/100</span>
            </div>
            <div style={{ marginTop: 8, fontSize: 11 }}>
              <span className="swatch" style={{ background: "#ff6a3d" }} />chosen route
              <span className="swatch" style={{ background: "#c8cdd4", marginLeft: 12 }} />
              shortest path
            </div>
          </div>
        )}

        {/* alpha slider */}
        <div className="field">
          <label>
            Detour tolerance
            <span className="val">{alpha.toFixed(1)}</span>
          </label>
          <input
            type="range"
            min="0"
            max="3"
            step="0.1"
            value={alpha}
            onChange={(e) => setAlpha(parseFloat(e.target.value))}
          />
          <div className="ends">
            <span>Shortest</span>
            <span>Safest</span>
          </div>
        </div>

        {/* hour slider */}
        <div className="field">
          <label>
            Time of day
            <span className="val">
              {fmtHour(hour)} {sun?.is_night ? "🌙" : "☀️"}
            </span>
          </label>
          <input
            type="range"
            min="0"
            max="23"
            step="1"
            value={hour}
            onChange={(e) => setHour(parseInt(e.target.value))}
          />
          <div className="ends">
            <span>midnight</span>
            {sun && (
              <span>
                ☀ {fmtHour(Math.round(sun.sunrise))}–{fmtHour(Math.round(sun.sunset))}
              </span>
            )}
            <span>11pm</span>
          </div>
        </div>

        {/* layer inspector (PRD §8) */}
        <div className="field">
          <label>Inspect layer</label>
          <div className="toggles">
            {LAYERS.map((l) => (
              <label className="row" key={l.id} style={{ cursor: "pointer" }}>
                <input
                  type="radio"
                  name="layer"
                  checked={layer === l.id}
                  onChange={() => setLayer(l.id)}
                />
                {l.label}
                {(l.id === "dark" || l.id === "empty") && (
                  <span className="m3" title="only affects danger at night">night</span>
                )}
              </label>
            ))}
          </div>
        </div>

        {/* legend */}
        <div className="legend">
          <div className="bar" style={{ background: viridisGradient() }} />
          <div className="ends">
            <span>lower</span>
            <span>{LAYERS.find((l) => l.id === layer).label.toLowerCase()}</span>
            <span>higher</span>
          </div>
        </div>

        <div style={{ display: "flex", gap: 8, margin: "12px 0 6px" }}>
          <button className="btn" onClick={reset}>
            Reset points
          </button>
          <button className="btn" onClick={() => setShowWeights((s) => !s)}>
            ⚙ Weights {customWeights ? "•" : ""}
          </button>
        </div>

        {/* dev-only weights panel (PRD §6.5) */}
        {showWeights && (
          <div className="weights">
            <div className="whead">
              <span>Composite weights (dev)</span>
              <button className="linkbtn" onClick={() => setWeights(DEFAULT_WEIGHTS)}>
                reset
              </button>
            </div>
            {Object.keys(DEFAULT_WEIGHTS).map((k) => (
              <div className="wrow" key={k}>
                <span className="wlabel">{WEIGHT_LABELS[k]}</span>
                <input
                  type="range"
                  min="0"
                  max="0.8"
                  step="0.05"
                  value={weights[k]}
                  onChange={(e) =>
                    setWeights((w) => ({ ...w, [k]: parseFloat(e.target.value) }))
                  }
                />
                <span className="wval">{wsum > 0 ? Math.round((weights[k] / wsum) * 100) : 0}%</span>
              </div>
            ))}
            <div className="whint">
              Normalized to 100%. Edits re-score the heatmap and route live.
            </div>
          </div>
        )}

        <div className="hint">
          Hover any hex for its factor breakdown. Violent crime is a{" "}
          <b>rate per 1,000 residents</b> (2016 census) at neighbourhood resolution;
          collisions and lighting are finer. Stanley Park and Musqueam have no census
          population and show as grey "no data". Darkness and emptiness only raise
          danger after sunset.
        </div>
        {error && <div className="err">{error}</div>}
      </div>

      <div className="disclosure">
        <b>Reported incidents, not risk.</b> Reporting rates vary by area and offence type.
        Violent-crime locations are provided only at the neighbourhood level, and the category
        is a broad aggregate including domestic incidents (not predictive of risk to a passer-by).
        This is not a safety guarantee — use your own judgment.
      </div>

      {showAbout && (
        <>
          <div className="about-backdrop" onClick={() => setShowAbout(false)} />
          <div className="about">
            <button className="btn close" onClick={() => setShowAbout(false)}>
              ✕ close
            </button>
            <h2>How the model works</h2>
            <p>
              Every hex gets a danger score in [0,1] from four factors — reported violent
              crime, pedestrian collisions, street lighting, and "eyes on the street" —
              and routes are found by charging each street segment its length times{" "}
              <code>(1 + α · danger)</code>. The slider is α: at 0 you get the plain
              shortest path; higher values pay distance for lower exposure.
            </p>

            <h3>The data is coarser than it looks — on purpose</h3>
            <p>
              The VPD open data <b>fully redacts</b> violent-crime locations: every record
              carries zeroed coordinates, no street, no time. Violent crime therefore exists
              only at <b>neighbourhood resolution</b> (24 areas), and this map paints it
              flat within each area rather than faking block-level precision. It's also
              normalized to a <b>rate per 1,000 residents</b> (2016 census) — raw counts
              would paint downtown red simply for being busy. Stanley Park and Musqueam
              have no census population, so they're shown as grey "no data", never "safe".
            </p>

            <h3>Time of day is real</h3>
            <p>
              Darkness and emptiness penalties switch on at Vancouver's actual sunrise and
              sunset for today's date. "Eyes on the street" at each hour is the stronger of
              two signals: venues open late (OSM) and <b>transit service frequency at that
              hour</b> (TransLink GTFS) — a street with a frequent night bus isn't empty at
              2am even if every shop is closed.
            </p>

            <h3>Does it actually predict anything?</h3>
            <p>
              The one testable layer is collisions (real coordinates and dates). Training
              the surface on 2003–2020 and testing on 2021–2025 it never saw:
            </p>
            <table>
              <tbody>
                <tr>
                  <th>ROC AUC</th>
                  <td><b>0.886</b> (0.5 = chance)</td>
                </tr>
                <tr>
                  <th>Top 10% of hexes</th>
                  <td>capture <b>49%</b> of future collisions</td>
                </tr>
                <tr>
                  <th>Top 20% of hexes</th>
                  <td>capture <b>68%</b></td>
                </tr>
              </tbody>
            </table>
            <p>
              The crime layer cannot be validated the same way — its locations are redacted
              — so treat it as a reported-incident-rate map, not a prediction.
            </p>

            <h3>Limitations</h3>
            <p>
              Reported incidents ≠ risk; reporting rates vary by area and offence type. The
              violent-crime aggregate includes domestic incidents, which say little about
              risk to a passer-by. The census denominator misses commuters and visitors.
              Factor weights are documented judgment calls (see the ⚙ Weights panel), not
              fitted values. This is a personal project — not a safety product.
            </p>
          </div>
        </>
      )}
    </>
  );
}
