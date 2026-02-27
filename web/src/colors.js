// Viridis — sequential, perceptually uniform, colourblind-safe (PRD §8).
// We stop short of pure yellow at the top and cap opacity below full so the
// heatmap never overstates certainty on a rough model.
const VIRIDIS = [
  [68, 1, 84],
  [72, 40, 120],
  [62, 74, 137],
  [49, 104, 142],
  [38, 130, 142],
  [31, 158, 137],
  [53, 183, 121],
  [110, 206, 88],
  [181, 222, 43],
  [253, 231, 37],
];

function lerp(a, b, t) {
  return a + (b - a) * t;
}

// value in [0,1] -> [r,g,b]
export function viridis(value) {
  const v = Math.max(0, Math.min(1, value));
  const x = v * (VIRIDIS.length - 1);
  const i = Math.floor(x);
  const f = x - i;
  const c0 = VIRIDIS[i];
  const c1 = VIRIDIS[Math.min(i + 1, VIRIDIS.length - 1)];
  return [
    Math.round(lerp(c0[0], c1[0], f)),
    Math.round(lerp(c0[1], c1[1], f)),
    Math.round(lerp(c0[2], c1[2], f)),
  ];
}

// deck.gl fill: viridis + fixed alpha.
export function hexFill(value, alpha = 165) {
  return [...viridis(value), alpha];
}

// CSS gradient string for the legend swatch.
export function viridisGradient() {
  const stops = VIRIDIS.map(
    (c, i) =>
      `rgb(${c[0]},${c[1]},${c[2]}) ${Math.round((i / (VIRIDIS.length - 1)) * 100)}%`
  );
  return `linear-gradient(90deg, ${stops.join(", ")})`;
}
