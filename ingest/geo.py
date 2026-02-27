"""Shared geo helpers for the M3 layer ingesters.

All layers evaluate onto the SAME canonical hex grid produced by M0
(``crime_hexes.parquet``), so every ``*_hexes.parquet`` has one aligned row per
hex and ``core.scoring`` can merge them on ``h3``.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from core import config


def project_xy_to_latlng(x: np.ndarray, y: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """EPSG:26910 (UTM 10N, metres) -> WGS84 lat/lng."""
    from pyproj import Transformer

    tf = Transformer.from_crs(26910, 4326, always_xy=True)
    lng, lat = tf.transform(x, y)
    return np.asarray(lat), np.asarray(lng)


def canonical_hexes() -> pd.DataFrame:
    """The M0 hex grid: columns h3, lat, lng. Every layer aligns to this."""
    if not config.CRIME_HEXES_PARQUET.exists():
        raise FileNotFoundError(
            "crime_hexes.parquet missing — run `uv run python -m ingest.crime` first"
        )
    return pd.read_parquet(config.CRIME_HEXES_PARQUET)[["h3", "lat", "lng"]].copy()


def _local_metric_frame(lat: np.ndarray, lng: np.ndarray):
    """Local equirectangular frame (metres) centred on the mean point."""
    lat0 = float(np.mean(lat))
    m_per_deg_lat = 111_320.0
    m_per_deg_lng = 111_320.0 * np.cos(np.radians(lat0))
    lng0 = float(np.mean(lng))
    return (lng - lng0) * m_per_deg_lng, (lat - lat0) * m_per_deg_lat


def kde_density_at(
    points_lat: np.ndarray,
    points_lng: np.ndarray,
    query_lat: np.ndarray,
    query_lng: np.ndarray,
    bandwidth_m: float = config.KDE_BANDWIDTH_M,
    weights: np.ndarray | None = None,
) -> np.ndarray:
    """Isotropic Gaussian KDE with a FIXED bandwidth, evaluated at query points.

    Computed directly (rather than via scipy's sample-size bandwidth rule) so the
    smoothing reflects the known ~300 m positional uncertainty of the source, not
    the number of points (PRD §6.2). Optional per-point ``weights`` (e.g. transit
    departures per stop). Loops over queries and vectorises over the (larger)
    point set — fine for city-scale n.
    """
    all_lat = np.concatenate([points_lat, query_lat])
    all_lng = np.concatenate([points_lng, query_lng])
    x_all, y_all = _local_metric_frame(all_lat, all_lng)
    n = len(points_lat)
    px, py = x_all[:n], y_all[:n]
    qx, qy = x_all[n:], y_all[n:]

    if weights is None:
        w = np.ones(n)
    else:
        w = np.asarray(weights, dtype=float)
    total = w.sum()

    h2 = bandwidth_m * bandwidth_m
    norm = 1.0 / (2.0 * np.pi * h2) / max(total, 1e-12)
    out = np.empty(len(qx))
    for i in range(len(qx)):
        dx = px - qx[i]
        dy = py - qy[i]
        out[i] = norm * (w * np.exp(-0.5 * (dx * dx + dy * dy) / h2)).sum()
    return out


def percentile_rank(values: np.ndarray) -> np.ndarray:
    """Percentile rank in [0, 1] — robust to heavy right tails (PRD §6.3)."""
    return pd.Series(values).rank(pct=True).to_numpy()
