"""Unit tests for the composite scorer and weight handling (PRD §6.4–§6.5).

Pure-function tests — no data artifacts required.
"""

from __future__ import annotations

import math

import pytest

from core.config import Weights
from core.scoring import composite_danger

W = Weights()  # 0.40 / 0.25 / 0.20 / 0.15


def test_daytime_ignores_lighting_and_venues():
    """Darkness/emptiness penalties are strictly night-only (§6.4)."""
    d_unlit, f = composite_danger(0.5, 0.2, 0.0, 0.0, is_night=False, w=W)
    d_lit, _ = composite_danger(0.5, 0.2, 1.0, 1.0, is_night=False, w=W)
    assert d_unlit == d_lit == pytest.approx(W.crime * 0.5 + W.collision * 0.2)
    assert f["dark"] == 0.0 and f["empty"] == 0.0


def test_night_applies_inverted_penalties():
    """dark = w_dark*(1-lighting), empty = w_empty*(1-venues) at night."""
    d, f = composite_danger(0.5, 0.2, 0.3, 0.6, is_night=True, w=W)
    assert f["dark"] == pytest.approx(W.dark * 0.7)
    assert f["empty"] == pytest.approx(W.empty * 0.4)
    assert d == pytest.approx(sum(v for v in f.values()))


@pytest.mark.parametrize("night", [False, True])
def test_bounds(night):
    lo, _ = composite_danger(0.0, 0.0, 1.0, 1.0, is_night=night, w=W)
    hi, _ = composite_danger(1.0, 1.0, 0.0, 0.0, is_night=night, w=W)
    assert lo == 0.0
    assert hi <= 1.0 + 1e-9


def test_nan_crime_renormalizes_never_zero():
    """Unscored crime (§12 Q3): weights renormalize; worst case still hits 1.0."""
    nan = float("nan")
    d, f = composite_danger(nan, 1.0, 0.0, 0.0, is_night=True, w=W)
    assert f["crime"] is None
    # (w_dark + w_empty + w_collision) / (1 - w_crime) == 1 exactly.
    assert d == pytest.approx(1.0)
    # And a genuinely quiet, lit hex stays low — not inflated by the renorm.
    d2, _ = composite_danger(nan, 0.0, 1.0, 1.0, is_night=True, w=W)
    assert d2 == 0.0
    assert math.isfinite(d) and math.isfinite(d2)


def test_weights_normalized():
    w = Weights.normalized(2, 1, 1, 1)
    assert sum(w.as_dict().values()) == pytest.approx(1.0)
    assert w.crime == pytest.approx(0.4)
    # Zero/negative totals fall back to defaults rather than dividing by zero.
    assert Weights.normalized(0, 0, 0, 0) == Weights()
    assert Weights.normalized(-1, -2, 0, 0) == Weights()
    # Negatives are clamped, not passed through.
    w2 = Weights.normalized(-5, 1, 0, 0)
    assert w2.dark == pytest.approx(1.0) and w2.crime == 0.0
