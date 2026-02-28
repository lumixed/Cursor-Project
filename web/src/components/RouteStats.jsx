// The product's payoff line: what the detour cost, and what it bought.

import { BASELINE_CSS, ROUTE_CSS } from "../constants.js";
import { km, minutes } from "../format.js";

function headline(stats) {
  const extraMin = minutes(stats.length_m) - minutes(stats.baseline_length_m);
  const cost =
    stats.length_delta_pct > 0
      ? `${stats.length_delta_pct}% longer${extraMin > 0 ? ` (+${extraMin} min)` : ""}`
      : "same distance";
  const benefit =
    stats.danger_delta_pct < 0
      ? `${Math.abs(stats.danger_delta_pct)}% lower exposure`
      : "no safer route found";
  return { cost, benefit };
}

export default function RouteStats({ stats, pending }) {
  if (!stats) return null;
  const { cost, benefit } = headline(stats);

  return (
    <div className="stats">
      <div className={pending ? "body pending" : "body"}>
        <div className="headline">
          <b className="cost">{cost}</b>
          {" · "}
          <b>{benefit}</b>
        </div>

        <div className="grid">
          <span>Distance</span>
          <span className="n">
            {km(stats.length_m)} km · ~{minutes(stats.length_m)} min
          </span>
          <span>Shortest</span>
          <span className="n">
            {km(stats.baseline_length_m)} km · ~{minutes(stats.baseline_length_m)} min
          </span>
          <span>Mean danger</span>
          <span className="n">{(stats.mean_danger * 100).toFixed(0)}/100</span>
          <span>Shortest danger</span>
          <span className="n">{(stats.baseline_mean_danger * 100).toFixed(0)}/100</span>
        </div>

        <div style={{ marginTop: 8, fontSize: 11 }}>
          <span className="swatch" style={{ background: ROUTE_CSS }} />
          chosen route
          <span className="swatch" style={{ background: BASELINE_CSS, marginLeft: 12 }} />
          shortest path
        </div>
      </div>

      {pending && <div className="updating">recalculating route…</div>}
    </div>
  );
}
