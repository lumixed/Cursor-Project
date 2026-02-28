// The two sliders, the layer inspector, and the legend.

import { LAYERS } from "../constants.js";
import { fmtHour } from "../format.js";
import { viridisGradient } from "../colors.js";

export function AlphaSlider({ alpha, onChange }) {
  return (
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
        aria-label="Detour tolerance"
        onChange={(e) => onChange(parseFloat(e.target.value))}
      />
      <div className="ends">
        <span>Shortest</span>
        <span>Safest</span>
      </div>
    </div>
  );
}

export function HourSlider({ hour, sun, onChange }) {
  return (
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
        aria-label="Time of day"
        onChange={(e) => onChange(parseInt(e.target.value, 10))}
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
  );
}

export function LayerPicker({ layer, onChange }) {
  return (
    <div className="field">
      <label>Inspect layer</label>
      <div className="toggles">
        {LAYERS.map((l) => (
          <label className="row" key={l.id} style={{ cursor: "pointer" }}>
            <input
              type="radio"
              name="layer"
              checked={layer === l.id}
              onChange={() => onChange(l.id)}
            />
            {l.label}
            {(l.id === "dark" || l.id === "empty") && (
              <span className="m3" title="only affects danger at night">
                night
              </span>
            )}
          </label>
        ))}
      </div>
    </div>
  );
}

export function Legend({ layer }) {
  const active = LAYERS.find((l) => l.id === layer) ?? LAYERS[0];
  return (
    <div className="legend">
      <div className="bar" style={{ background: viridisGradient() }} />
      <div className="ends">
        <span>lower</span>
        <span>{active.label.toLowerCase()}</span>
        <span>higher</span>
      </div>
    </div>
  );
}

export function GeocodeInputs({ text, onTextChange, onSubmit }) {
  return ["origin", "destination"].map((which) => (
    <div className="geocode" key={which}>
      <input
        placeholder={which === "origin" ? "Start address…" : "Destination address…"}
        value={text[which]}
        aria-label={which === "origin" ? "Start address" : "Destination address"}
        onChange={(e) => onTextChange(which, e.target.value)}
        onKeyDown={(e) => e.key === "Enter" && onSubmit(which)}
      />
      <button onClick={() => onSubmit(which)}>Set</button>
    </div>
  ));
}
