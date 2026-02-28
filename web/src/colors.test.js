import { describe, expect, it } from "vitest";

import { hexFill, viridis, viridisGradient } from "./colors.js";

describe("viridis", () => {
  it("spans dark purple to yellow", () => {
    expect(viridis(0)).toEqual([68, 1, 84]);
    expect(viridis(1)).toEqual([253, 231, 37]);
  });

  it("clamps out-of-range values rather than producing garbage", () => {
    expect(viridis(-3)).toEqual(viridis(0));
    expect(viridis(50)).toEqual(viridis(1));
  });

  it("increases in luminance monotonically", () => {
    const lum = ([r, g, b]) => 0.2126 * r + 0.7152 * g + 0.0722 * b;
    const samples = [0, 0.2, 0.4, 0.6, 0.8, 1].map((v) => lum(viridis(v)));
    for (let i = 1; i < samples.length; i++) {
      expect(samples[i]).toBeGreaterThan(samples[i - 1]);
    }
  });

  it("returns integer channels in range", () => {
    for (const v of [0, 0.13, 0.5, 0.77, 1]) {
      for (const channel of viridis(v)) {
        expect(Number.isInteger(channel)).toBe(true);
        expect(channel).toBeGreaterThanOrEqual(0);
        expect(channel).toBeLessThanOrEqual(255);
      }
    }
  });
});

describe("hexFill", () => {
  it("appends a sub-full alpha so the basemap stays readable", () => {
    const fill = hexFill(0.5);
    expect(fill).toHaveLength(4);
    expect(fill[3]).toBeLessThan(255);
  });

  it("honours an explicit alpha", () => {
    expect(hexFill(0.5, 200)[3]).toBe(200);
  });
});

describe("viridisGradient", () => {
  it("produces a CSS gradient anchored at both ends", () => {
    const g = viridisGradient();
    expect(g).toMatch(/^linear-gradient\(90deg, /);
    expect(g).toContain("0%");
    expect(g).toContain("100%");
  });
});
