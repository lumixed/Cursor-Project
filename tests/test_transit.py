"""Transit frequency layer (PRD §5.3)."""

from __future__ import annotations

import pytest

from core import config
from ingest.transit import gtfs_hour


@pytest.mark.parametrize(
    "t, hour",
    [
        ("07:05:00", 7),
        ("23:59:59", 23),
        ("25:30:00", 1),   # GTFS times wrap past midnight
        ("24:00:00", 0),
        ("garbage", None),
        (None, None),
    ],
)
def test_gtfs_hour(t, hour):
    assert gtfs_hour(t) == hour


@pytest.mark.skipif(
    not config.TRANSIT_HEXES_PARQUET.exists(), reason="run ingest.transit first"
)
def test_transit_parquet_shape_and_variation():
    import pandas as pd

    df = pd.read_parquet(config.TRANSIT_HEXES_PARQUET)
    assert set(df["hour"]) == set(range(24))
    assert df["transit_pct"].between(0, 1).all()
    # Frequency must genuinely vary by hour for a typical hex (§5.3: "frequency
    # at the queried hour, not stop presence").
    per_hex_spread = df.groupby("h3")["transit_pct"].agg(lambda s: s.max() - s.min())
    assert per_hex_spread.median() > 0.05


@pytest.mark.skipif(
    not (config.TRANSIT_HEXES_PARQUET.exists() and config.CRIME_HEXES_PARQUET.exists()),
    reason="run ingest first",
)
def test_eyes_uses_stronger_signal():
    """eyes = max(venues, transit-at-hour) — never weaker than venues alone."""
    from core.scoring import build_surface

    s = build_surface(hour=2)
    assert all(
        r["eyes_pct"] >= r["open_venue_pct"] - 1e-9 for r in s.raw.values()
    )
    # And transit must lift at least some hexes above their venue signal at 2am
    # (night-bus corridors with closed venues).
    lifted = sum(
        1 for r in s.raw.values() if r["eyes_pct"] > r["open_venue_pct"] + 0.05
    )
    assert lifted > 50
