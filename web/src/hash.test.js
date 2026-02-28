import { describe, expect, it } from "vitest";

import { buildHash, parseHash } from "./hash.js";

describe("parseHash", () => {
  it("reads a full share link", () => {
    const s = parseHash("#o=49.23400,-123.15500&d=49.27900,-123.08800&a=2.5&h=2&l=crime");
    expect(s.origin).toEqual([49.234, -123.155]);
    expect(s.destination).toEqual([49.279, -123.088]);
    expect(s.alpha).toBe(2.5);
    expect(s.hour).toBe(2);
    expect(s.layer).toBe("crime");
  });

  it("returns nulls for an empty hash rather than throwing", () => {
    expect(parseHash("")).toEqual({
      origin: null,
      destination: null,
      alpha: null,
      hour: null,
      layer: null,
    });
  });

  it("clamps out-of-range slider values instead of trusting the URL", () => {
    expect(parseHash("#a=99&h=99").alpha).toBe(3);
    expect(parseHash("#a=99&h=99").hour).toBe(23);
    expect(parseHash("#a=-5&h=-5").alpha).toBe(0);
    expect(parseHash("#a=-5&h=-5").hour).toBe(0);
  });

  it("rejects malformed points and unknown layers", () => {
    expect(parseHash("#o=nonsense").origin).toBeNull();
    expect(parseHash("#o=49.2").origin).toBeNull();
    expect(parseHash("#o=49.2,not-a-number").origin).toBeNull();
    expect(parseHash("#l=does-not-exist").layer).toBeNull();
  });
});

describe("buildHash", () => {
  const state = {
    origin: [49.234, -123.155],
    destination: [49.279, -123.088],
    alpha: 2.5,
    hour: 2,
    layer: "crime",
  };

  it("round-trips through parseHash", () => {
    expect(parseHash(`#${buildHash(state)}`)).toEqual(state);
  });

  it("omits the default layer to keep links short", () => {
    expect(buildHash({ ...state, layer: "composite" })).not.toContain("l=");
  });

  it("omits missing endpoints", () => {
    const hash = buildHash({ ...state, origin: null, destination: null });
    expect(hash).not.toContain("o=");
    expect(hash).not.toContain("d=");
    expect(hash).toContain("a=2.5");
  });
});
