// Hex hover tooltip: the factor breakdown that makes the score interpretable
// rather than a black box. Plain HTML because deck.gl's getTooltip takes a
// string, not a React node.

import { points } from "./format.js";

function row(label, value) {
  const shown = value == null ? "no data" : points(value);
  return `<div style="display:flex;justify-content:space-between;gap:14px">
            <span>${label}</span>
            <span style="font-variant-numeric:tabular-nums">${shown}</span>
          </div>`;
}

/** deck.gl getTooltip handler. Returns null for anything that isn't a hex. */
export function hexTooltip({ object }) {
  if (!object || object.crime_count === undefined) return null;
  const f = object.factors;

  const crimeLine = object.crime_scored
    ? `${object.crime_count.toLocaleString()} violent incidents ·
       ${object.crime_rate_per_1k}/1k residents (2003–now)`
    : "no census population — crime unscored, other factors only";

  return {
    html: `<b>${object.neighbourhood}</b>
           <div style="margin:3px 0 7px;font-size:13px">
             Danger <b>${points(object.danger)}</b>/100</div>
           <div style="color:#9aa5b1;margin-bottom:3px">contribution (of 100)</div>
           ${row("Crime", f.crime)}
           ${row("Darkness", f.dark)}
           ${row("Emptiness", f.empty)}
           ${row("Collision", f.collision)}
           <div style="margin-top:6px;color:#9aa5b1">${crimeLine}</div>`,
    className: "deck-tooltip",
  };
}
