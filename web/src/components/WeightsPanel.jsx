// Dev-only composite weight sliders (PRD §6.5). Four independent sliders that
// never have to sum to 1 — the backend normalizes them — so the displayed
// percentage is each weight's share of the current total.

import { DEFAULT_WEIGHTS, WEIGHT_LABELS } from "../constants.js";

export default function WeightsPanel({ weights, onChange, onReset }) {
  const total = Object.values(weights).reduce((a, b) => a + b, 0);

  return (
    <div className="weights">
      <div className="whead">
        <span>Composite weights (dev)</span>
        <button className="linkbtn" onClick={onReset}>
          reset
        </button>
      </div>

      {Object.keys(DEFAULT_WEIGHTS).map((key) => (
        <div className="wrow" key={key}>
          <span className="wlabel">{WEIGHT_LABELS[key]}</span>
          <input
            type="range"
            min="0"
            max="0.8"
            step="0.05"
            value={weights[key]}
            aria-label={`${WEIGHT_LABELS[key]} weight`}
            onChange={(e) => onChange(key, parseFloat(e.target.value))}
          />
          <span className="wval">
            {total > 0 ? Math.round((weights[key] / total) * 100) : 0}%
          </span>
        </div>
      ))}

      <div className="whint">Normalized to 100%. Edits re-score the heatmap and route live.</div>
    </div>
  );
}
