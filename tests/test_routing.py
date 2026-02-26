"""M1 acceptance tests (PRD milestone M1).

Requires the cached walk graph (``uv run python -m ingest.network``) and the
crime layer (``uv run python -m ingest.crime --download``). Skips cleanly if
either artifact is missing so the suite stays runnable without network access.
"""

from __future__ import annotations

import networkx as nx
import pytest

from core import config, routing, scoring
from ingest.network import build_walk_graph

# Dunbar -> Central Business District. The shortest path heads into the
# high-danger downtown core; lower-exposure corridors exist, so a high-alpha
# route measurably detours (≈ +5% distance for ≈ -17% exposure under the M3
# composite). Chosen because it detours in both day and night.
ORIGIN = (49.2560, -123.1850)
DEST = (49.2820, -123.1180)
DETOUR_ALPHA = 3.0

pytestmark = pytest.mark.skipif(
    not (config.WALK_GRAPH_PATH.exists() and config.CRIME_HEXES_PARQUET.exists()),
    reason="run ingest.network and ingest.crime first",
)


@pytest.fixture(scope="module")
def graph():
    g = build_walk_graph()
    surface = scoring.build_surface(hour=12)
    routing.annotate_edge_layers(g, surface)
    return g


def test_alpha0_matches_osmnx_shortest_path(graph):
    """At alpha=0 the route is a plain shortest path by length."""
    import osmnx as ox

    src = routing.nearest_node(graph, *ORIGIN)
    dst = routing.nearest_node(graph, *DEST)

    ours = routing.route(graph, ORIGIN, DEST, alpha=0.0)
    ox_path = ox.shortest_path(graph, src, dst, weight="length")

    # Same total length (node sequences can differ on ties, lengths cannot).
    our_len = ours.length_m
    ox_len = sum(
        min(d.get("length", 0.0) for d in graph[u][v].values())
        for u, v in zip(ox_path[:-1], ox_path[1:])
    )
    assert our_len == pytest.approx(ox_len, rel=1e-6)


def test_high_alpha_is_longer_and_safer(graph):
    """At a high alpha the route detours: longer, and lower mean danger."""
    out = routing.route_with_baseline(graph, ORIGIN, DEST, alpha=DETOUR_ALPHA)
    s = out["stats"]
    assert s["length_m"] > s["baseline_length_m"]
    assert s["mean_danger"] < s["baseline_mean_danger"]
    assert out["route"]["coordinates"] != out["baseline"]["coordinates"]


def test_route_is_connected(graph):
    """Returned node path is a valid walk in the graph."""
    r = routing.route(graph, ORIGIN, DEST, alpha=1.0)
    for u, v in zip(r.nodes[:-1], r.nodes[1:]):
        assert graph.has_edge(u, v)


def test_snap_distance_flags_water(graph):
    """Points on streets snap within metres; open water snaps hundreds of
    metres — the API uses this to reject harbour/ocean clicks."""
    _, on_street = routing.nearest_node_with_distance(graph, 49.2627, -123.1207)
    _, in_inlet = routing.nearest_node_with_distance(graph, 49.298, -123.085)
    assert on_street < 100
    assert in_inlet > 500


def test_time_of_day_raises_night_danger(graph):
    """M3: night adds darkness/emptiness penalties, so exposure rises at 02:00
    versus 14:00 for the same route request (requires the M3 layers)."""
    if not (config.LIGHTING_HEXES_PARQUET.exists() and config.VENUE_HEXES_PARQUET.exists()):
        pytest.skip("run ingest.lighting and ingest.venues first")
    day = routing.route_with_baseline(graph, ORIGIN, DEST, alpha=2.0, is_night=False)
    night = routing.route_with_baseline(graph, ORIGIN, DEST, alpha=2.0, is_night=True)
    assert night["stats"]["mean_danger"] > day["stats"]["mean_danger"]
