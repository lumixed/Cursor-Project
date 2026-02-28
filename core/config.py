"""Central configuration for Safe Route Vancouver.

Everything tunable lives here rather than as inline constants (PRD §6.5).
The dev-only debug panel and CLI flags read from this module.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

# --- Paths -----------------------------------------------------------------

ROOT = Path(__file__).resolve().parent.parent
DATA_RAW = ROOT / "data" / "raw"
DATA_PROCESSED = ROOT / "data" / "processed"

CRIME_HEXES_PARQUET = DATA_PROCESSED / "crime_hexes.parquet"
COLLISION_HEXES_PARQUET = DATA_PROCESSED / "collision_hexes.parquet"
LIGHTING_HEXES_PARQUET = DATA_PROCESSED / "lighting_hexes.parquet"
VENUE_HEXES_PARQUET = DATA_PROCESSED / "venue_hexes.parquet"
TRANSIT_HEXES_PARQUET = DATA_PROCESSED / "transit_hexes.parquet"
WALK_GRAPH_PATH = DATA_PROCESSED / "walk_graph.graphml"

# Fast-load form of the same graph. Parsing 67 MB of GraphML XML costs ~1.1 GB
# of transient memory even though the resulting graph is only ~100 MB, which is
# enough to OOM a small container. The pickle skips the XML parser entirely.
# Written alongside the GraphML by ingest.network; the GraphML stays the
# portable, human-inspectable source of truth.
WALK_GRAPH_PICKLE = DATA_PROCESSED / "walk_graph.pkl"

# M3 layer tunables.
LIGHTING_BUFFER_M = 25.0  # pole influence radius (PRD §5.2)
VENUE_OPEN_LATE_HOUR = 22  # a venue counts as "open late" if open past this


# --- Spatial index (PRD §6.1) ----------------------------------------------

# H3 resolution 9: ~174m edge, ~0.105 km2/cell. Vancouver's walkable extent
# comes to 1,569 cells — small enough to serve the whole grid in one request.
H3_RESOLUTION = 9

# --- Positional uncertainty smoothing (PRD §6.2) ---------------------------

# Default KDE bandwidth (metres) for diffuse ambient signals (open-late venues,
# transit): you can see and reach a lit, busy street from a block or two away,
# so generous smoothing is conceptually right there.
KDE_BANDWIDTH_M = 300.0

# Collisions carry real, intersection-anchored coordinates (no provider
# offsetting), and the temporal backtest shows skill rises monotonically as
# bandwidth shrinks (AUC 0.90 @ 100m vs 0.83 @ 300m — analysis/
# bandwidth_sensitivity.py). 150m keeps most of that gain while staying at the
# hex scale (~174m edge) rather than tuning to the single best held-out value.
KDE_BANDWIDTH_COLLISIONS_M = 150.0

# Resolution of the KDE evaluation grid, in metres. The density is evaluated on
# a regular grid and then sampled at each hex centroid.
KDE_GRID_STEP_M = 100.0

# --- Study area ------------------------------------------------------------

PLACE_NAME = "City of Vancouver, British Columbia, Canada"

# Vancouver's latitude/longitude, used for sunrise/sunset (PRD §6.4) and as a
# fallback bounding box.
VANCOUVER_LAT = 49.2827
VANCOUVER_LNG = -123.1207

# Local timezone for sunrise/sunset calculations.
TIMEZONE = "America/Vancouver"

# --- Composite score weights (PRD §6.5) ------------------------------------


@dataclass(frozen=True)
class Weights:
    """Composite danger weights. Must sum to 1.0."""

    crime: float = 0.40
    dark: float = 0.25
    empty: float = 0.20
    collision: float = 0.15

    def __post_init__(self) -> None:
        total = self.crime + self.dark + self.empty + self.collision
        if abs(total - 1.0) > 1e-6:
            raise ValueError(f"weights must sum to 1.0, got {total}")

    def as_dict(self) -> dict[str, float]:
        return {
            "crime": self.crime,
            "dark": self.dark,
            "empty": self.empty,
            "collision": self.collision,
        }

    @staticmethod
    def normalized(crime: float, dark: float, empty: float, collision: float) -> Weights:
        """Build weights from any non-negative values, scaled to sum to 1.

        Used by the dev weights panel so four independent sliders never have to
        sum to exactly 1. Falls back to the defaults if the total is zero.
        """
        vals = [max(0.0, v) for v in (crime, dark, empty, collision)]
        total = sum(vals)
        if total <= 0:
            return Weights()
        c, d, e, k = (v / total for v in vals)
        return Weights(crime=c, dark=d, empty=e, collision=k)


WEIGHTS = Weights()

# --- Routing (PRD §6.6, §12 Q4) --------------------------------------------

# Detour tolerance. alpha=0 is the plain shortest path; higher alpha trades
# distance for lower danger. User-controlled in [0, 3].
ALPHA_MIN = 0.0
ALPHA_MAX = 3.0

# Default alpha. Not 0 (the app has no purpose at 0) but not so high it
# overstates confidence in a rough model (PRD §12 Q4).
ALPHA_DEFAULT = 1.0


@dataclass(frozen=True)
class ScoringConfig:
    """Bundle passed around scoring/routing so callers can override for tests
    or the debug panel without touching module globals."""

    h3_resolution: int = H3_RESOLUTION
    kde_bandwidth_m: float = KDE_BANDWIDTH_M
    kde_grid_step_m: float = KDE_GRID_STEP_M
    weights: Weights = field(default_factory=Weights)


DEFAULT_SCORING = ScoringConfig()
