"""Guard the collision surface's predictive skill (temporal backtest).

Skips cleanly when the raw VPD archive isn't present (it's gitignored).
"""

from __future__ import annotations

import pytest

from core import config

_SRC = config.DATA_RAW / "crimedata_csv_all_years.zip"

pytestmark = pytest.mark.skipif(
    not _SRC.exists(), reason="run `uv run python -m ingest.crime --download` first"
)


def test_surface_beats_chance():
    from analysis.backtest_collisions import backtest

    res = backtest(_SRC)
    # The KDE surface must predict held-out collisions well above chance.
    assert res["auc"] > 0.65
    # And concentrate risk: the top 10% of hexes should capture far more than
    # the 10% a random ranking would.
    assert res["capture"][0.10] > 0.25
