"""Shared fixtures.

The point of this module is that the *behavioural* tests — routing detours,
edge annotation, the API contract — must run on a fresh clone with no network
access and no ingested artifacts. So instead of depending on the real 57k-node
Vancouver graph and the real VPD data, they run against a small synthetic city:
a lattice of streets over a hand-built danger surface.

Layout (viewed north-up), a 2.1 km square lattice with a dangerous "wall" of
hexes down the middle that stops short of the north and south edges::

        . . . . . . . . . . . . .
        . . . . . ███ . . . . . .     ███ = high crime, high collisions,
        . . . . . ███ . . . . . .           unlit, no open venues
        A . . . . ███ . . . . . B
        . . . . . ███ . . . . . .     A -> B is the routed pair
        . . . . . ███ . . . . . .
        . . . . . . . . . . . . .     (gaps north and south = the detour)

The shortest path from A to B goes straight through the wall; a high-alpha
route should bend around one of the gaps. That is the whole product in
miniature, and it exercises the real code paths — ``annotate_edge_layers``,
``composite_danger``, the Dijkstra weight callable — with no data downloads.

The integration tests in ``test_routing.py`` / ``test_census.py`` still cover
the real artifacts and still skip without them.
"""

from __future__ import annotations

import h3
import networkx as nx
import numpy as np
import pandas as pd
import pytest

from core import config

# --- Synthetic city geometry ----------------------------------------------

GRID_N = 15  # nodes per side
STEP_M = 150.0  # spacing between adjacent nodes, metres
BASE_LAT = 49.250  # somewhere over land in Vancouver, away from water
BASE_LNG = -123.135

M_PER_DEG_LAT = 111_320.0
M_PER_DEG_LNG = 111_320.0 * float(np.cos(np.radians(BASE_LAT)))

SPAN_M = (GRID_N - 1) * STEP_M

# The dangerous wall, as a fraction of the lattice span. Sized so that going
# around it is genuinely cheaper than crossing it at high alpha, but genuinely
# more expensive at alpha=0 — otherwise the fixture couldn't tell the two apart.
WALL_X = (0.35, 0.65)
WALL_Y = (0.35, 0.65)


def _latlng(x_m: float, y_m: float) -> tuple[float, float]:
    """Metre offsets from the lattice origin -> (lat, lng)."""
    return BASE_LAT + y_m / M_PER_DEG_LAT, BASE_LNG + x_m / M_PER_DEG_LNG


def _xy(lat: float, lng: float) -> tuple[float, float]:
    """(lat, lng) -> metre offsets from the lattice origin."""
    return (lng - BASE_LNG) * M_PER_DEG_LNG, (lat - BASE_LAT) * M_PER_DEG_LAT


def _node_id(row: int, col: int) -> int:
    return row * GRID_N + col


def _is_wall(lat: float, lng: float) -> bool:
    x, y = _xy(lat, lng)
    return (
        WALL_X[0] * SPAN_M <= x <= WALL_X[1] * SPAN_M
        and WALL_Y[0] * SPAN_M <= y <= WALL_Y[1] * SPAN_M
    )


@pytest.fixture(scope="session")
def synthetic_graph() -> nx.MultiDiGraph:
    """A lattice walking graph shaped like the real osmnx output.

    Node attrs ``x``/``y`` (lng/lat) and edge attr ``length`` in metres are all
    ``core.routing`` requires, so this stands in for the real graph. Edges are
    bidirectional, as in a walking network.
    """
    g = nx.MultiDiGraph()
    for r in range(GRID_N):
        for c in range(GRID_N):
            lat, lng = _latlng(c * STEP_M, r * STEP_M)
            g.add_node(_node_id(r, c), x=lng, y=lat)

    for r in range(GRID_N):
        for c in range(GRID_N):
            if c + 1 < GRID_N:
                a, b = _node_id(r, c), _node_id(r, c + 1)
                g.add_edge(a, b, length=STEP_M)
                g.add_edge(b, a, length=STEP_M)
            if r + 1 < GRID_N:
                a, b = _node_id(r, c), _node_id(r + 1, c)
                g.add_edge(a, b, length=STEP_M)
                g.add_edge(b, a, length=STEP_M)
    return g


@pytest.fixture(scope="session")
def synthetic_layers() -> pd.DataFrame:
    """A layer frame in exactly the shape ``scoring.load_layers`` returns.

    Covers every hex the lattice touches (sampled finely enough that no cell is
    missed), marks the wall hexes dangerous on all four layers, and leaves the
    far north-east corner with NaN ``crime_pct`` to exercise the
    no-census-population masking path.
    """
    cells: dict[str, tuple[float, float]] = {}
    step = 50.0
    n = int(SPAN_M // step) + 1
    for i in range(n):
        for j in range(n):
            lat, lng = _latlng(i * step, j * step)
            cells.setdefault(h3.latlng_to_cell(lat, lng, config.H3_RESOLUTION), (lat, lng))

    rows = []
    for cell in cells:
        clat, clng = h3.cell_to_latlng(cell)
        x, y = _xy(clat, clng)
        bad = _is_wall(clat, clng)
        # No-data corner, kept clear of the routed corridor.
        unscored = x > 0.85 * SPAN_M and y > 0.85 * SPAN_M
        # A frequent night bus runs along the eastern approach, so "eyes on the
        # street" there comes from transit rather than from open venues.
        night_bus = (not bad) and x > 0.75 * SPAN_M
        rows.append(
            {
                "h3": cell,
                "lat": clat,
                "lng": clng,
                "neighbourhood": "Nowhere" if unscored else ("Wall" if bad else "Quiet"),
                "crime_count": 400 if bad else 12,
                "crime_rate_per_1k": np.nan if unscored else (9.0 if bad else 1.0),
                "crime_scored": not unscored,
                "crime_pct": np.nan if unscored else (0.95 if bad else 0.05),
                "collision_pct": 0.90 if bad else 0.10,
                "lighting_pct": 0.05 if bad else 0.95,
                # The bus corridor has almost no open venues on purpose: its
                # "eyes on the street" has to come from transit or not at all.
                "open_venue_pct": 0.05 if bad else (0.10 if night_bus else 0.85),
                "night_bus": night_bus,
            }
        )

    df = pd.DataFrame(rows)
    for h in range(24):
        # Frequent 06:00-23:00, thinner overnight — enough that the 02:00
        # surface still sees more transit than venues on the bus corridor.
        level = 0.85 if 6 <= h <= 23 else 0.60
        df[f"t{h}"] = np.where(df["night_bus"], level, 0.0)
    return df.drop(columns=["night_bus"])


@pytest.fixture(scope="session")
def synthetic_surface(synthetic_layers):
    """Night-time (02:00) surface over the synthetic city."""
    from core import scoring

    return scoring.build_surface(hour=2, layers=synthetic_layers)


@pytest.fixture(scope="session")
def annotated_graph(synthetic_graph, synthetic_surface):
    """The lattice with per-edge layer values attached, as the API does once."""
    from core import routing

    g = synthetic_graph.copy()
    routing.annotate_edge_layers(g, synthetic_surface)
    return g


@pytest.fixture(scope="session")
def west_to_east() -> tuple[tuple[float, float], tuple[float, float]]:
    """A -> B across the middle of the lattice, straight through the wall."""
    mid = SPAN_M / 2
    return _latlng(0.0, mid), _latlng(SPAN_M, mid)
