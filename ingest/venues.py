"""M3 — Eyes on the street layer (PRD §5.3).

Queries OSM (via OSMnx/Overpass) for features carrying an ``opening_hours`` tag,
keeps those open past 22:00, and derives a per-hex "activity" metric =
percentile-ranked open-late-venue density. Higher ``open_venue_pct`` = more eyes
on the street; the night emptiness penalty is ``1 - open_venue_pct``.

Caveat honoured (PRD §5.3): a MISSING ``opening_hours`` tag is treated as
*unknown*, never as *closed* — we only ever count positive open-late signals, so
absence never manufactures danger. OSM coverage is patchy/chain-biased; this is a
proxy, not a census.

This is only half of the eyes-on-the-street signal. Transit service frequency
is built separately by :mod:`ingest.transit`, and the two are combined at
scoring time as ``max(open_venue_pct, transit_pct[hour])`` — a street with a
frequent night bus is not empty even when every venue is shut.

    uv run python -m ingest.venues            # queries Overpass (network)

Writes ``data/processed/venue_hexes.parquet`` (h3, open_venue_pct).
"""

from __future__ import annotations

import argparse
import re
from pathlib import Path

import pandas as pd

from core import config
from ingest import geo

_TIME = re.compile(r"(\d{1,2}):(\d{2})")


def open_past(hours: str, cutoff_hour: int = config.VENUE_OPEN_LATE_HOUR) -> bool:
    """Heuristic: does this opening_hours string indicate open past ``cutoff``?

    Not a full opening_hours parser — good enough to separate late-night activity
    from daytime-only. Handles 24/7 and ranges that close late or wrap past
    midnight (e.g. 18:00-02:00).
    """
    if not isinstance(hours, str):
        return False
    s = hours.strip().lower()
    if "24/7" in s or "24 hours" in s:
        return True
    # Scan HH:MM-HH:MM ranges.
    tokens = _TIME.findall(s)
    times = [int(h) * 60 + int(m) for h, m in tokens]
    # Pair consecutive times as (start, end) ranges.
    for i in range(0, len(times) - 1, 2):
        start, end = times[i], times[i + 1]
        if end < start:  # wraps past midnight -> definitely open late
            return True
        if end >= cutoff_hour * 60:
            return True
    return False


def load_open_late_points(cfg: config.ScoringConfig) -> pd.DataFrame:
    import osmnx as ox

    gdf = ox.features_from_place(config.PLACE_NAME, tags={"opening_hours": True})
    gdf = gdf[gdf["opening_hours"].notna()].copy()
    gdf = gdf[gdf["opening_hours"].map(open_past)]

    pts = gdf.geometry.representative_point()
    return pd.DataFrame({"lat": pts.y.to_numpy(), "lng": pts.x.to_numpy()})


def build_venue_hexes(cfg: config.ScoringConfig | None = None) -> pd.DataFrame:
    cfg = cfg or config.DEFAULT_SCORING
    hexes = geo.canonical_hexes()
    venues = load_open_late_points(cfg)
    print(f"open-late venues found: {len(venues)}")

    # KDE-smooth the venue points (like collisions) rather than counting per hex.
    # Raw hex counts are severely zero-inflated — most hexes tie at 0, so their
    # percentile rank collapses to a single mid value and the emptiness gradient
    # is destroyed. A density surface gives every hex a smooth, distinct value.
    density = geo.kde_density_at(
        venues["lat"].to_numpy(),
        venues["lng"].to_numpy(),
        hexes["lat"].to_numpy(),
        hexes["lng"].to_numpy(),
    )
    hexes["open_venue_pct"] = geo.percentile_rank(density)
    return hexes[["h3", "open_venue_pct"]]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="M3 eyes-on-the-street layer")
    ap.add_argument("--out", type=Path, default=config.VENUE_HEXES_PARQUET)
    args = ap.parse_args(argv)

    df = build_venue_hexes()
    args.out.parent.mkdir(parents=True, exist_ok=True)
    df.to_parquet(args.out, index=False)
    print(
        f"wrote {len(df)} hexes -> {args.out}  "
        f"(open_venue_pct range [{df.open_venue_pct.min():.3f}, {df.open_venue_pct.max():.3f}])"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
