import { useCallback, useEffect, useRef, useState } from "react";
import maplibregl from "maplibre-gl";
import "maplibre-gl/dist/maplibre-gl.css";
import { MapboxOverlay } from "@deck.gl/mapbox";

import { fetchHexes, fetchRoute, geocode } from "./api.js";
import { BASEMAP_STYLE, DEFAULT_WEIGHTS, DEMO, VANCOUVER } from "./constants.js";
import { parseHash, writeHash } from "./hash.js";
import { hexTooltip } from "./tooltip.js";
import { useDeckLayers } from "./useDeckLayers.js";
import AboutModal from "./components/AboutModal.jsx";
import RouteStats from "./components/RouteStats.jsx";
import WeightsPanel from "./components/WeightsPanel.jsx";
import {
  AlphaSlider,
  GeocodeInputs,
  HourSlider,
  LayerPicker,
  Legend,
} from "./components/Controls.jsx";

const HASH_INIT = parseHash();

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
  const [routePending, setRoutePending] = useState(false);
  const [error, setError] = useState(null);
  const [geoText, setGeoText] = useState({ origin: "", destination: "" });
  const [weights, setWeights] = useState(DEFAULT_WEIGHTS);
  const [showWeights, setShowWeights] = useState(false);
  const [showAbout, setShowAbout] = useState(false);

  // Only send overrides to the backend when they differ from the defaults, so
  // the default surface stays cache-friendly.
  const customWeights = sameWeights(weights, DEFAULT_WEIGHTS) ? null : weights;

  // Keep refs of origin/destination for the map-click closure (avoids stale state).
  const originRef = useRef(null);
  const destinationRef = useRef(null);
  useEffect(() => {
    originRef.current = origin;
  }, [origin]);
  useEffect(() => {
    destinationRef.current = destination;
  }, [destination]);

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
      getTooltip: hexTooltip,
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
  }, []);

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
  const weightsKey = JSON.stringify(customWeights);
  useEffect(() => {
    let stale = false;
    fetchHexes(hour, customWeights)
      .then((d) => {
        if (stale) return;
        setHexes(d.hexes);
        setSun({ sunrise: d.sunrise, sunset: d.sunset, is_night: d.is_night });
      })
      .catch((e) => !stale && setError(String(e)));
    return () => {
      stale = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [hour, weightsKey]);

  // --- fetch route when inputs are ready (debounced for slider drags) ---
  useEffect(() => {
    if (!origin || !destination) {
      setRoute(null);
      setRoutePending(false);
      return;
    }
    // A route takes ~1s on the real graph, so until it lands the panel is
    // still showing the *previous* result. Mark it pending rather than let
    // stale numbers sit next to the slider position the user just moved to.
    const id = ++routeReqId.current;
    setRoutePending(true);
    const t = setTimeout(() => {
      fetchRoute({ origin, destination, alpha, hour, weights: customWeights })
        .then((r) => {
          if (id !== routeReqId.current) return; // superseded by a newer request
          setRoute(r);
          setError(null);
          setRoutePending(false);
        })
        .catch((e) => {
          if (id !== routeReqId.current) return;
          setError(String(e));
          setRoutePending(false);
        });
    }, 120);
    return () => clearTimeout(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [origin, destination, alpha, hour, weightsKey]);

  // --- push the layer stack to deck ---
  const deckLayers = useDeckLayers({ hexes, layer, route, origin, destination });
  useEffect(() => {
    overlayRef.current?.setProps({ layers: deckLayers });
  }, [deckLayers]);

  // --- handlers ---
  const doGeocode = useCallback(
    async (which) => {
      const q = geoText[which].trim();
      if (!q) return;
      try {
        const pt = await geocode(q);
        if (which === "origin") setOrigin(pt);
        else setDestination(pt);
        setError(null);
        mapRef.current?.flyTo({ center: [pt[1], pt[0]], zoom: 13.5 });
      } catch (e) {
        setError(`Geocode: ${e.message}`);
      }
    },
    [geoText]
  );

  const reset = () => {
    setOrigin(null);
    setDestination(null);
    setRoute(null);
    setError(null);
  };

  const runDemo = (demoHour) => {
    setOrigin(DEMO.origin);
    setDestination(DEMO.destination);
    setAlpha(DEMO.alpha);
    setHour(demoHour);
    setLayer("composite");
    mapRef.current?.flyTo({ center: DEMO.center, zoom: DEMO.zoom });
  };

  return (
    <>
      <div id="map" ref={mapContainer} />

      <div className="panel">
        <h1>Safe Route Vancouver</h1>
        <div className="sub">
          Trade a little distance for a lower-exposure walk. Click the map to set <b>A</b> then{" "}
          <b>B</b> — or try{" "}
          <button className="linkbtn" onClick={() => runDemo(14)}>
            a 2pm walk
          </button>{" "}
          vs{" "}
          <button className="linkbtn" onClick={() => runDemo(2)}>
            the same walk at 2am
          </button>
          .{" "}
          <button className="linkbtn" onClick={() => setShowAbout(true)}>
            How the model works →
          </button>
        </div>

        <GeocodeInputs
          text={geoText}
          onTextChange={(which, value) => setGeoText((g) => ({ ...g, [which]: value }))}
          onSubmit={doGeocode}
        />

        <RouteStats stats={route?.stats} pending={routePending} />

        <AlphaSlider alpha={alpha} onChange={setAlpha} />
        <HourSlider hour={hour} sun={sun} onChange={setHour} />
        <LayerPicker layer={layer} onChange={setLayer} />
        <Legend layer={layer} />

        <div style={{ display: "flex", gap: 8, margin: "12px 0 6px" }}>
          <button className="btn" onClick={reset}>
            Reset points
          </button>
          <button className="btn" onClick={() => setShowWeights((s) => !s)}>
            ⚙ Weights {customWeights ? "•" : ""}
          </button>
        </div>

        {showWeights && (
          <WeightsPanel
            weights={weights}
            onChange={(key, value) => setWeights((w) => ({ ...w, [key]: value }))}
            onReset={() => setWeights(DEFAULT_WEIGHTS)}
          />
        )}

        <div className="hint">
          Hover any hex for its factor breakdown. Violent crime is a{" "}
          <b>rate per 1,000 residents</b> (2016 census) at neighbourhood resolution; collisions and
          lighting are finer. Stanley Park and Musqueam have no census population and show as grey
          "no data". Darkness and emptiness only raise danger after sunset.
        </div>
        {error && <div className="err">{error}</div>}
      </div>

      <div className="disclosure">
        <b>Reported incidents, not risk.</b> Reporting rates vary by area and offence type.
        Violent-crime locations are provided only at the neighbourhood level, and the category is a
        broad aggregate including domestic incidents (not predictive of risk to a passer-by). This
        is not a safety guarantee — use your own judgment.
      </div>

      {showAbout && <AboutModal onClose={() => setShowAbout(false)} />}
    </>
  );
}
