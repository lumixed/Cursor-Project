import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import RouteStats from "./RouteStats.jsx";

const stats = {
  length_m: 2450,
  baseline_length_m: 2100,
  mean_danger: 0.31,
  baseline_mean_danger: 0.47,
  length_delta_pct: 16.7,
  danger_delta_pct: -34.0,
};

describe("RouteStats", () => {
  it("renders nothing without a route", () => {
    const { container } = render(<RouteStats stats={null} />);
    expect(container).toBeEmptyDOMElement();
  });

  it("states the cost and the benefit of the detour", () => {
    render(<RouteStats stats={stats} />);
    expect(screen.getByText(/16\.7% longer/)).toBeInTheDocument();
    expect(screen.getByText(/34% lower exposure/)).toBeInTheDocument();
  });

  it("reports walking time alongside distance", () => {
    render(<RouteStats stats={stats} />);
    expect(screen.getByText(/2\.45 km · ~31 min/)).toBeInTheDocument();
    expect(screen.getByText(/2\.10 km · ~26 min/)).toBeInTheDocument();
  });

  it("marks the numbers stale while a new route is in flight", () => {
    const { container } = render(<RouteStats stats={stats} pending />);
    // The previous result stays visible (no layout jump) but is dimmed and
    // labelled, so it is never read as belonging to the new slider position.
    expect(container.querySelector(".body")).toHaveClass("pending");
    expect(screen.getByText(/recalculating route/i)).toBeInTheDocument();
  });

  it("shows no stale marker once the route has landed", () => {
    const { container } = render(<RouteStats stats={stats} pending={false} />);
    expect(container.querySelector(".body")).not.toHaveClass("pending");
    expect(screen.queryByText(/recalculating route/i)).not.toBeInTheDocument();
  });

  it("says so plainly when no safer route exists", () => {
    render(
      <RouteStats
        stats={{ ...stats, length_delta_pct: 0, danger_delta_pct: 0 }}
      />
    );
    expect(screen.getByText(/same distance/)).toBeInTheDocument();
    expect(screen.getByText(/no safer route found/)).toBeInTheDocument();
  });
});
