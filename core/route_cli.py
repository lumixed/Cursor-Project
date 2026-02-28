"""M1 CLI — two coordinate pairs + alpha -> GeoJSON route and stats to stdout.

    uv run python -m core.route_cli \
        --origin 49.2827 -123.1207 \
        --dest   49.2606 -123.2460 \
        --alpha 2.0

Acceptance (M1): at alpha=0 the path matches osmnx.shortest_path; at alpha=2 it
returns a measurably different, longer, lower-mean-danger path; routing < 1s.
"""

from __future__ import annotations

import argparse
import json
import sys
import time

from core import config, routing, scoring
from ingest.network import build_walk_graph


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="M1 routing CLI")
    ap.add_argument("--origin", type=float, nargs=2, metavar=("LAT", "LNG"), required=True)
    ap.add_argument("--dest", type=float, nargs=2, metavar=("LAT", "LNG"), required=True)
    ap.add_argument("--alpha", type=float, default=config.ALPHA_DEFAULT)
    ap.add_argument("--hour", type=int, default=12)
    args = ap.parse_args(argv)

    t0 = time.perf_counter()
    graph = build_walk_graph()
    surface = scoring.build_surface(hour=args.hour)
    routing.annotate_edge_layers(graph, surface)
    t_prep = time.perf_counter() - t0

    t1 = time.perf_counter()
    result = routing.route_with_baseline(
        graph,
        tuple(args.origin),
        tuple(args.dest),
        args.alpha,
        is_night=surface.is_night,
        hour=args.hour,
    )
    t_route = time.perf_counter() - t1

    result["timing_s"] = {"prep": round(t_prep, 3), "route": round(t_route, 3)}
    json.dump(result, sys.stdout, indent=2)
    sys.stdout.write("\n")
    print(
        f"# alpha={args.alpha}: {result['stats']['length_delta_pct']:+.1f}% distance, "
        f"{result['stats']['danger_delta_pct']:+.1f}% exposure  "
        f"(route {t_route * 1000:.0f}ms)",
        file=sys.stderr,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
