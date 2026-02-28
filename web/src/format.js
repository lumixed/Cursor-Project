// Small display helpers, shared by the panel and the tooltip.

/** 21 -> "21:00" */
export const fmtHour = (h) => `${String(h).padStart(2, "0")}:00`;

/** Walking time at a typical 4.8 km/h (80 m/min), rounded to whole minutes. */
export const minutes = (m) => Math.round(m / 80);

/** A [0,1] score as whole "points out of 100". */
export const points = (x) => (x * 100).toFixed(0);

/** Metres as kilometres, 2dp. */
export const km = (m) => (m / 1000).toFixed(2);
