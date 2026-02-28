import { describe, expect, it } from "vitest";

import { hexTooltip } from "./tooltip.js";

const hex = {
  h3: "89283082837ffff",
  danger: 0.42,
  factors: { crime: 0.2, dark: 0.1, empty: 0.07, collision: 0.05 },
  neighbourhood: "Strathcona",
  crime_count: 1234,
  crime_scored: true,
  crime_rate_per_1k: 9.1,
};

describe("hexTooltip", () => {
  it("ignores non-hex picks", () => {
    expect(hexTooltip({ object: null })).toBeNull();
    expect(hexTooltip({ object: { some: "other layer" } })).toBeNull();
  });

  it("shows the neighbourhood, score and factor breakdown", () => {
    const { html } = hexTooltip({ object: hex });
    expect(html).toContain("Strathcona");
    expect(html).toContain("42"); // danger out of 100
    expect(html).toContain("Crime");
    expect(html).toContain("Collision");
    expect(html).toContain("1,234");
    expect(html).toContain("9.1/1k residents");
  });

  it('renders an unscored factor as "no data", never as zero', () => {
    const { html } = hexTooltip({
      object: { ...hex, factors: { ...hex.factors, crime: null } },
    });
    expect(html).toContain("no data");
  });

  it("explains why a whole hex is unscored", () => {
    const { html } = hexTooltip({
      object: { ...hex, crime_scored: false, crime_rate_per_1k: null },
    });
    expect(html).toContain("no census population");
    expect(html).not.toContain("/1k residents (2003");
  });
});
