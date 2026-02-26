"""Graph construction, edge cost, and Dijkstra routing (PRD §6.6, milestone M1).

Edge cost (PRD §6.6):

    danger(e, t) = length-weighted mean of danger(h, t) over hexes e traverses
    w(e, t)      = length(e) * (1 + alpha * danger(e, t))

alpha in [0, 3], user-controlled. alpha=0 is the plain shortest path.
"""

from __future__ import annotations

from dataclasses import dataclass

import h3
import networkx as nx

from core import config
from core.scoring import HexSurface, composite_danger

# Sampling step (metres) when mapping an edge to the hexes it traverses.
_EDGE_SAMPLE_STEP_M = 40.0

# Per-edge layer tuple order: (crime_pct, collision_pct, lighting_pct, open_venue_pct).
# Defaults for hexes off the grid: no crime/collision, fully lit / lively (no penalty).
_LAYER_DEFAULT = (0.0, 0.0, 1.0, 1.0)


# --- Edge danger annotation ------------------------------------------------


def _edge_points(u_data: dict, v_data: dict, attrs: dict) -> list[tuple[float, float]]:
    """Return (lat, lng) samples along an edge, using its geometry if present."""
    geom = attrs.get("geometry")
    if geom is not None:
        length = attrs.get("length", geom.length)
        n = max(2, int(length // _EDGE_SAMPLE_STEP_M) + 1)
        pts = [geom.interpolate(i / (n - 1), normalized=True) for i in range(n)]
        return [(p.y, p.x) for p in pts]  # shapely x=lng, y=lat
    # Straight edge: interpolate between the two node coordinates.
    lat1, lng1 = u_data["y"], u_data["x"]
    lat2, lng2 = v_data["y"], v_data["x"]
    length = attrs.get("length", 0.0)
    n = max(2, int(length // _EDGE_SAMPLE_STEP_M) + 1)
    return [
        (lat1 + (lat2 - lat1) * i / (n - 1), lng1 + (lng2 - lng1) * i / (n - 1))
        for i in range(n)
    ]


def annotate_edge_layers(
    graph: nx.MultiDiGraph,
    surface: HexSurface,
    cfg: config.ScoringConfig | None = None,
) -> nx.MultiDiGraph:
    """Attach the four raw layer values (length-weighted mean over traversed
    hexes) to every edge, once. Hour-dependent danger is then computed cheaply
    at route time, so the graph is annotated a single time regardless of hour.
    """
    cfg = cfg or config.DEFAULT_SCORING
    res = cfg.h3_resolution
    nodes = graph.nodes
    raw = surface.raw

    import math

    import numpy as np

    transit24 = surface.transit24
    zeros24 = np.zeros(24)

    for u, v, attrs in graph.edges(data=True):
        pts = _edge_points(nodes[u], nodes[v], attrs)
        n = len(pts)
        acc = [0.0, 0.0, 0.0, 0.0]
        acc_t = np.zeros(24)  # hourly transit frequency along the edge (§5.3)
        crime_n = 0  # crime_pct may be NaN (unscored hexes) — average what exists
        for la, lo in pts:
            cell = h3.latlng_to_cell(la, lo, res)
            r = raw.get(cell)
            if r is None:
                vals = _LAYER_DEFAULT
            else:
                vals = (r["crime_pct"], r["collision_pct"], r["lighting_pct"], r["open_venue_pct"])
                acc_t += transit24.get(cell, zeros24)
            if not math.isnan(vals[0]):
                acc[0] += vals[0]
                crime_n += 1
            for k in range(1, 4):
                acc[k] += vals[k]
        if n:
            crime = acc[0] / crime_n if crime_n else float("nan")
            attrs["layers"] = (crime, acc[1] / n, acc[2] / n, acc[3] / n)
            attrs["transit24"] = acc_t / n
        else:
            attrs["layers"] = _LAYER_DEFAULT
            attrs["transit24"] = zeros24
    return graph


def _edge_eyes(attrs: dict, hour: int) -> float:
    """Eyes-on-the-street for an edge at ``hour``: max(venues, transit) (§5.3)."""
    venues = attrs.get("layers", _LAYER_DEFAULT)[3]
    t24 = attrs.get("transit24")
    return max(venues, float(t24[hour])) if t24 is not None else venues


def _edge_danger(attrs: dict, is_night: bool, hour: int, w: config.Weights) -> float:
    layers = attrs.get("layers", _LAYER_DEFAULT)
    eyes = _edge_eyes(attrs, hour)
    return composite_danger(layers[0], layers[1], layers[2], eyes, is_night, w)[0]


# --- Cost function + routing -----------------------------------------------


def _make_weight(alpha: float, is_night: bool, hour: int, w: config.Weights):
    """networkx weight callable for a MultiDiGraph.

    Called as ``weight(u, v, keydict)`` where ``keydict`` maps edge-key -> attrs.
    Returns the minimum cost over parallel edges.
    """

    def weight(u, v, keydict):
        best = None
        for attrs in keydict.values():
            length = attrs.get("length", 1.0)
            danger = _edge_danger(attrs, is_night, hour, w)
            cost = length * (1.0 + alpha * danger)
            if best is None or cost < best:
                best = cost
        return best

    return weight


@dataclass
class RouteResult:
    nodes: list[int]
    coords: list[tuple[float, float]]  # (lng, lat) for GeoJSON
    length_m: float
    mean_danger: float

    def to_geojson(self) -> dict:
        return {
            "type": "LineString",
            "coordinates": [[lng, lat] for lng, lat in self.coords],
        }


def _min_length_key(keydict: dict) -> dict:
    return min(keydict.values(), key=lambda a: a.get("length", float("inf")))


def _route_stats(
    graph: nx.MultiDiGraph, path: list[int], is_night: bool, hour: int, w: config.Weights
) -> RouteResult:
    """Reconstruct geometry and compute length + length-weighted mean danger."""
    coords: list[tuple[float, float]] = []
    total_len = 0.0
    weighted_danger = 0.0

    for u, v in zip(path[:-1], path[1:]):
        attrs = _min_length_key(graph[u][v])
        length = attrs.get("length", 0.0)
        danger = _edge_danger(attrs, is_night, hour, w)
        total_len += length
        weighted_danger += danger * length

        geom = attrs.get("geometry")
        if geom is not None:
            seg = [(x, y) for x, y in geom.coords]  # (lng, lat)
        else:
            seg = [
                (graph.nodes[u]["x"], graph.nodes[u]["y"]),
                (graph.nodes[v]["x"], graph.nodes[v]["y"]),
            ]
        if coords and seg and coords[-1] == seg[0]:
            seg = seg[1:]
        coords.extend(seg)

    mean_danger = weighted_danger / total_len if total_len else 0.0
    return RouteResult(path, coords, total_len, mean_danger)


def _node_coord_arrays(graph: nx.MultiDiGraph):
    """Cache (node_ids, lat, lng) arrays on the graph for fast nearest search."""
    cache = graph.graph.get("_node_coords")
    if cache is None:
        import numpy as np

        ids = list(graph.nodes)
        lat = np.fromiter((graph.nodes[n]["y"] for n in ids), dtype=float, count=len(ids))
        lng = np.fromiter((graph.nodes[n]["x"] for n in ids), dtype=float, count=len(ids))
        cache = (np.array(ids), lat, lng)
        graph.graph["_node_coords"] = cache
    return cache


def nearest_node(graph: nx.MultiDiGraph, lat: float, lng: float) -> int:
    """Nearest graph node to (lat, lng) via equirectangular distance.

    Avoids osmnx's scikit-learn dependency; exact enough over a single city.
    """
    return nearest_node_with_distance(graph, lat, lng)[0]


def nearest_node_with_distance(
    graph: nx.MultiDiGraph, lat: float, lng: float
) -> tuple[int, float]:
    """(nearest node, snap distance in metres) — lets callers reject points
    that are nowhere near the walking network (harbour, ocean, off-city)."""
    import numpy as np

    ids, nlat, nlng = _node_coord_arrays(graph)
    cos_lat = np.cos(np.radians(lat))
    dx = (nlng - lng) * cos_lat
    dy = nlat - lat
    d2 = dx * dx + dy * dy
    i = int(np.argmin(d2))
    dist_m = float(np.sqrt(d2[i]) * 111_320.0)
    return int(ids[i]), dist_m


def route(
    graph: nx.MultiDiGraph,
    origin: tuple[float, float],
    destination: tuple[float, float],
    alpha: float,
    is_night: bool = False,
    hour: int = 12,
    w: config.Weights | None = None,
) -> RouteResult:
    """Dijkstra route from origin to destination (both (lat, lng)) at ``alpha``.

    The graph must already be annotated via :func:`annotate_edge_layers`.
    ``hour`` selects the transit-frequency slice for the emptiness penalty.
    """
    w = w or config.WEIGHTS
    src = nearest_node(graph, *origin)
    dst = nearest_node(graph, *destination)
    path = nx.shortest_path(graph, src, dst, weight=_make_weight(alpha, is_night, hour, w))
    return _route_stats(graph, path, is_night, hour, w)


def route_with_baseline(
    graph: nx.MultiDiGraph,
    origin: tuple[float, float],
    destination: tuple[float, float],
    alpha: float,
    is_night: bool = False,
    hour: int = 12,
    w: config.Weights | None = None,
) -> dict:
    """Return the chosen route, the alpha=0 baseline, and comparison stats.

    The comparison is the product (PRD §7): "18% longer, 41% lower exposure".
    """
    w = w or config.WEIGHTS
    chosen = route(graph, origin, destination, alpha, is_night, hour, w)
    baseline = route(graph, origin, destination, 0.0, is_night, hour, w)

    def pct_delta(new: float, base: float) -> float:
        return 100.0 * (new - base) / base if base else 0.0

    return {
        "route": chosen.to_geojson(),
        "baseline": baseline.to_geojson(),
        "stats": {
            "length_m": round(chosen.length_m, 1),
            "baseline_length_m": round(baseline.length_m, 1),
            "mean_danger": round(chosen.mean_danger, 4),
            "baseline_mean_danger": round(baseline.mean_danger, 4),
            "length_delta_pct": round(pct_delta(chosen.length_m, baseline.length_m), 1),
            "danger_delta_pct": round(
                pct_delta(chosen.mean_danger, baseline.mean_danger), 1
            ),
        },
    }
