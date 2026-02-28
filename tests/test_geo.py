"""Properties of the shared geo helpers (PRD §6.2, §6.3).

These underpin every layer, so their invariants are worth pinning down: the KDE
must be a fixed-bandwidth density (not scipy's sample-size rule), and the
percentile rank must be the monotone, tail-robust transform the composite
assumes.
"""

from __future__ import annotations

import numpy as np
import pytest

from ingest.geo import kde_density_at, percentile_rank


def test_unusable_graph_pickle_falls_back_instead_of_crashing(tmp_path):
    """The pickle is a derived cache. A stale or truncated one must degrade to
    the GraphML path, not take the API down at startup."""
    from ingest.network import _load_pickle

    assert _load_pickle(tmp_path / "does-not-exist.pkl") is None

    corrupt = tmp_path / "walk_graph.pkl"
    corrupt.write_bytes(b"not a pickle")
    assert _load_pickle(corrupt) is None


def test_percentile_rank_is_monotone_and_bounded():
    values = np.array([0.0, 3.0, 1.0, 100.0, 2.0])
    ranks = percentile_rank(values)
    assert ranks.min() > 0.0 and ranks.max() == pytest.approx(1.0)
    # Order is preserved: ranking the sorted values gives sorted ranks.
    assert np.all(np.argsort(values) == np.argsort(ranks))


def test_percentile_rank_is_robust_to_heavy_tails():
    """The reason for ranking at all: one extreme value must not compress
    everything else into the bottom of the range (PRD §6.3)."""
    modest = np.array([1.0, 2.0, 3.0, 4.0, 5.0])
    with_outlier = np.array([1.0, 2.0, 3.0, 4.0, 10_000.0])
    assert np.allclose(percentile_rank(modest), percentile_rank(with_outlier))


def test_percentile_rank_ties_share_a_rank():
    ranks = percentile_rank(np.array([5.0, 5.0, 5.0, 9.0]))
    assert ranks[0] == ranks[1] == ranks[2]
    assert ranks[3] > ranks[0]


def test_kde_peaks_at_the_points_and_decays():
    """Density is highest on top of a point and falls off with distance."""
    lat = np.array([49.26])
    lng = np.array([-123.12])
    # Query at the point, ~150 m north, and ~1.5 km north.
    q_lat = np.array([49.26, 49.26 + 150 / 111_320, 49.26 + 1500 / 111_320])
    q_lng = np.array([-123.12, -123.12, -123.12])

    d = kde_density_at(lat, lng, q_lat, q_lng, bandwidth_m=300.0)
    assert d[0] > d[1] > d[2]
    assert d[2] < d[0] / 100


def test_kde_bandwidth_is_fixed_not_sample_size_driven():
    """Doubling the number of coincident points must not change the shape of
    the surface — the bandwidth encodes positional uncertainty, not n."""
    one_lat, one_lng = np.array([49.26]), np.array([-123.12])
    many_lat = np.full(50, 49.26)
    many_lng = np.full(50, -123.12)

    q_lat = np.array([49.26, 49.26 + 300 / 111_320])
    q_lng = np.array([-123.12, -123.12])

    a = kde_density_at(one_lat, one_lng, q_lat, q_lng, bandwidth_m=300.0)
    b = kde_density_at(many_lat, many_lng, q_lat, q_lng, bandwidth_m=300.0)
    # Normalized by total weight, so identical points give an identical surface.
    assert np.allclose(a, b)
    # A narrower bandwidth concentrates the same mass more tightly.
    narrow = kde_density_at(one_lat, one_lng, q_lat, q_lng, bandwidth_m=100.0)
    assert narrow[0] > a[0]
    assert narrow[1] / narrow[0] < a[1] / a[0]


def test_kde_weights_are_respected():
    """Transit stops are weighted by departures, so a busy stop must dominate."""
    lat = np.array([49.260, 49.270])
    lng = np.array([-123.12, -123.12])
    q_lat, q_lng = lat.copy(), lng.copy()

    even = kde_density_at(lat, lng, q_lat, q_lng, bandwidth_m=200.0)
    skewed = kde_density_at(lat, lng, q_lat, q_lng, bandwidth_m=200.0, weights=np.array([9.0, 1.0]))
    assert even[0] == pytest.approx(even[1])
    assert skewed[0] > skewed[1]
