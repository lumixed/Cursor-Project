"""Census denominator + no-data masking (PRD §5.5, §12 Q3)."""

from __future__ import annotations

import math

import pytest

from core import config, scoring
from ingest.census import DEFAULT_SRC, parse_population

pytestmark = pytest.mark.skipif(
    not DEFAULT_SRC.exists(), reason="census extract missing from data/raw"
)


def test_parse_population_maps_names():
    pop = parse_population(DEFAULT_SRC)
    assert len(pop) == 22
    # CoV -> VPD name mapping applied.
    assert "Central Business District" in pop.index  # was "Downtown"
    assert "Arbutus Ridge" in pop.index  # was "Arbutus-Ridge"
    # Sanity: city total in the right ballpark (2016 CSD ≈ 631k).
    assert 600_000 < pop.sum() < 700_000


@pytest.mark.skipif(not config.CRIME_HEXES_PARQUET.exists(), reason="run ingest.crime first")
def test_unscored_hexes_masked_not_safe():
    """Stanley Park / Musqueam: crime NaN, composite renormalized — never 0."""
    import pandas as pd

    df = pd.read_parquet(config.CRIME_HEXES_PARQUET)
    unscored = df[~df["crime_scored"]]
    assert set(unscored["neighbourhood"]) == {"Stanley Park", "Musqueam"}
    assert unscored["crime_pct"].isna().all()

    surface = scoring.build_surface(hour=2)  # night: dark/empty penalties active
    h3_id = unscored.iloc[0]["h3"]
    assert surface.factors[h3_id]["crime"] is None  # no data, not zero
    danger = surface.danger[h3_id]
    assert math.isfinite(danger) and danger > 0  # scored from remaining factors


@pytest.mark.skipif(not config.CRIME_HEXES_PARQUET.exists(), reason="run ingest.crime first")
def test_scored_ranks_rates_not_counts():
    """CBD has the most incidents but Strathcona the highest per-capita rate."""
    import pandas as pd

    df = pd.read_parquet(config.CRIME_HEXES_PARQUET)
    nb = df[df["crime_scored"]].drop_duplicates("neighbourhood")
    top_rate = nb.loc[nb["crime_pct"].idxmax(), "neighbourhood"]
    top_count = nb.loc[nb["crime_count"].idxmax(), "neighbourhood"]
    assert top_rate == "Strathcona"
    assert top_count == "Central Business District"
