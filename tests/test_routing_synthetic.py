"""Routing behaviour on the synthetic city — runs with no data artifacts.

These are the tests that guard the actual product promise (alpha trades
distance for exposure, and the trade is monotone), on a fixture small enough to
run on every commit. ``test_routing.py`` covers the same properties against the
real Vancouver graph when the artifacts exist.
"""

from __future__ import annotations

import math
from itertools import pairwise

import pytest

from core import config, routing
from tests.conftest import _is_wall


def _wall_hexes_on(coords) -> set[str]:
    """The dangerous hexes a GeoJSON (lng, lat) line actually passes through."""
    import h3

    return {
        cell
        for lng, lat in coords
        if _is_wall(*h3.cell_to_latlng(cell := h3.latlng_to_cell(lat, lng, config.H3_RESOLUTION)))
    }


def test_alpha_zero_is_the_shortest_path(annotated_graph, west_to_east):
    """alpha=0 must reproduce a plain length-only Dijkstra, exactly."""
    import networkx as nx

    origin, dest = west_to_east
    ours = routing.route(annotated_graph, origin, dest, alpha=0.0, is_night=True)

    src = routing.nearest_node(annotated_graph, *origin)
    dst = routing.nearest_node(annotated_graph, *dest)
    plain = nx.shortest_path_length(annotated_graph, src, dst, weight="length")

    assert ours.length_m == pytest.approx(plain, rel=1e-9)


def test_shortest_path_crosses_the_wall(annotated_graph, west_to_east):
    """Sanity check on the fixture: the cheap route really is the dangerous one."""
    origin, dest = west_to_east
    r = routing.route(annotated_graph, origin, dest, alpha=0.0, is_night=True)
    assert _wall_hexes_on(r.coords)


def test_high_alpha_detours_around_the_wall(annotated_graph, west_to_east):
    """The product claim: pay some distance, avoid the high-exposure hexes."""
    origin, dest = west_to_east
    out = routing.route_with_baseline(annotated_graph, origin, dest, alpha=3.0, is_night=True)
    stats = out["stats"]

    assert stats["length_m"] > stats["baseline_length_m"]
    assert stats["mean_danger"] < stats["baseline_mean_danger"]
    assert stats["length_delta_pct"] > 0
    assert stats["danger_delta_pct"] < 0
    # And it genuinely leaves the wall rather than just shuffling within it.
    chosen_wall = _wall_hexes_on(out["route"]["coordinates"])
    baseline_wall = _wall_hexes_on(out["baseline"]["coordinates"])
    assert len(chosen_wall) < len(baseline_wall)


def test_exposure_decreases_monotonically_with_alpha(annotated_graph, west_to_east):
    """Raising alpha must never make the chosen route more exposed."""
    origin, dest = west_to_east
    results = [
        routing.route(annotated_graph, origin, dest, alpha=a, is_night=True)
        for a in (0.0, 0.5, 1.0, 2.0, 3.0)
    ]
    dangers = [r.mean_danger for r in results]
    lengths = [r.length_m for r in results]

    for lo, hi in pairwise(dangers):
        assert hi <= lo + 1e-9
    for lo, hi in pairwise(lengths):
        assert hi >= lo - 1e-6
    assert dangers[-1] < dangers[0]


def test_night_is_more_dangerous_than_day(annotated_graph, west_to_east):
    """Darkness and emptiness only apply after sunset, so the same path costs
    more exposure at night."""
    origin, dest = west_to_east
    day = routing.route(annotated_graph, origin, dest, alpha=0.0, is_night=False)
    night = routing.route(annotated_graph, origin, dest, alpha=0.0, is_night=True)
    assert night.mean_danger > day.mean_danger


def test_route_is_a_connected_walk(annotated_graph, west_to_east):
    origin, dest = west_to_east
    r = routing.route(annotated_graph, origin, dest, alpha=1.5, is_night=True)
    assert len(r.nodes) > 1
    for u, v in pairwise(r.nodes):
        assert annotated_graph.has_edge(u, v)


def test_geojson_shape(annotated_graph, west_to_east):
    origin, dest = west_to_east
    gj = routing.route(annotated_graph, origin, dest, alpha=1.0, is_night=True).to_geojson()
    assert gj["type"] == "LineString"
    assert len(gj["coordinates"]) >= 2
    # GeoJSON is (lng, lat) — guard against the classic transposition bug.
    assert all(-180 <= lng <= 180 and -90 <= lat <= 90 for lng, lat in gj["coordinates"])
    assert all(lng < 0 and lat > 0 for lng, lat in gj["coordinates"])  # Vancouver


def test_edges_are_annotated_with_finite_layers(annotated_graph):
    """``annotate_edge_layers`` must leave every edge scorable."""
    for _, _, attrs in annotated_graph.edges(data=True):
        layers = attrs["layers"]
        assert len(layers) == 4
        # crime may be NaN (unscored hexes); the other three never are.
        assert all(math.isfinite(v) for v in layers[1:])
        assert attrs["transit24"].shape == (24,)


def test_unscored_crime_never_scores_as_safe(annotated_graph):
    """An edge whose crime input is NaN must still get a finite danger, drawn
    from the remaining factors with the weights renormalized."""
    nan_edges = [
        attrs for _, _, attrs in annotated_graph.edges(data=True) if math.isnan(attrs["layers"][0])
    ]
    assert nan_edges, "fixture should contain a no-census-population corner"
    for attrs in nan_edges:
        danger = routing._edge_danger(attrs, is_night=True, hour=2, w=config.WEIGHTS)
        assert math.isfinite(danger)
        assert danger > 0.0


def test_eyes_uses_the_stronger_of_venues_and_transit(annotated_graph):
    """A street with a frequent night bus is not "empty" even with venues shut."""
    bus_edges = [
        attrs for _, _, attrs in annotated_graph.edges(data=True) if attrs["transit24"][2] > 0.5
    ]
    assert bus_edges, "fixture should contain a night-bus corridor"
    for attrs in bus_edges:
        venues = attrs["layers"][3]
        assert routing._edge_eyes(attrs, hour=2) >= venues
    assert any(routing._edge_eyes(a, hour=2) > a["layers"][3] + 0.05 for a in bus_edges)


def test_snap_distance_grows_with_offset(synthetic_graph):
    """The API rejects far-from-street clicks using this distance."""
    from tests.conftest import SPAN_M, _latlng

    on_grid = _latlng(SPAN_M / 2, SPAN_M / 2)
    _, near = routing.nearest_node_with_distance(synthetic_graph, *on_grid)
    far = _latlng(SPAN_M / 2, SPAN_M + 3000.0)
    _, distant = routing.nearest_node_with_distance(synthetic_graph, *far)

    assert near < STEP_M_HALF_TOLERANCE
    assert distant > 2500.0


STEP_M_HALF_TOLERANCE = 120.0  # half the lattice spacing, plus slack


def test_custom_weights_change_the_route_cost(annotated_graph, west_to_east):
    """Zeroing every factor but lighting must still produce a valid, cheaper-lit
    route — the dev weights panel depends on this path."""
    origin, dest = west_to_east
    only_dark = config.Weights.normalized(0, 1, 0, 0)
    r = routing.route(annotated_graph, origin, dest, alpha=3.0, is_night=True, w=only_dark)
    baseline = routing.route(annotated_graph, origin, dest, alpha=0.0, is_night=True, w=only_dark)
    assert r.mean_danger < baseline.mean_danger
