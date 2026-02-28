"""Danger scoring: composite + time-of-day (PRD §6.3–§6.5).

Composite (PRD §6.5), with time-of-day (§6.4) applied to the two layers that
genuinely change between afternoon and 2am:

    danger(h,t) = w_crime*crime_pct + w_dark*dark_penalty(h,t)
                + w_empty*empty_penalty(h,t) + w_collision*collision_pct

    dark_penalty(h,t)  = (1 - lighting_pct)   if night else 0
    empty_penalty(h,t) = (1 - open_venue_pct) if night else 0

Night is defined by real Vancouver sunrise/sunset (core.solar), not a clock.
``composite_danger`` is a pure function reused by both the per-hex surface and
the per-edge routing cost, so the two can never drift.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd

from core import config
from core.solar import SunTimes, sun_times

# Raw per-hex layer inputs to the composite.
LAYER_COLS = ["crime_pct", "collision_pct", "lighting_pct", "open_venue_pct"]


def load_layers() -> pd.DataFrame:
    """Merge every available layer onto the M0 hex grid.

    Missing optional layers degrade gracefully: absent lighting/venues mean no
    darkness/emptiness penalty (pct=1 -> penalty 0); absent collisions mean
    collision_pct=0. Keeps a few extra columns for UI legibility.
    """
    if not config.CRIME_HEXES_PARQUET.exists():
        raise FileNotFoundError(
            "crime_hexes.parquet missing — run `uv run python -m ingest.crime` first"
        )
    df = pd.read_parquet(
        config.CRIME_HEXES_PARQUET
    )  # h3, lat, lng, neighbourhood, crime_count, crime_pct

    def merge(path: Path, col: str, default: float):
        nonlocal df
        if path.exists():
            df = df.merge(pd.read_parquet(path)[["h3", col]], on="h3", how="left")
        else:
            df[col] = default
        df[col] = df[col].fillna(default)

    merge(config.COLLISION_HEXES_PARQUET, "collision_pct", 0.0)
    merge(config.LIGHTING_HEXES_PARQUET, "lighting_pct", 1.0)
    merge(config.VENUE_HEXES_PARQUET, "open_venue_pct", 1.0)

    # Transit frequency by hour (PRD §5.3): long (h3, hour, transit_pct) ->
    # wide t0..t23 columns. Missing feed -> no transit signal (columns of 0),
    # which degrades gracefully to the venues-only emptiness penalty.
    if config.TRANSIT_HEXES_PARQUET.exists():
        wide = (
            pd.read_parquet(config.TRANSIT_HEXES_PARQUET)
            .pivot(index="h3", columns="hour", values="transit_pct")
            .rename(columns=lambda h: f"t{h}")
            .reset_index()
        )
        df = df.merge(wide, on="h3", how="left")
    for h in range(24):
        col = f"t{h}"
        if col not in df.columns:
            df[col] = 0.0
        df[col] = df[col].fillna(0.0)
    return df


def composite_danger(
    crime_pct: float,
    collision_pct: float,
    lighting_pct: float,
    open_venue_pct: float,
    is_night: bool,
    w: config.Weights,
) -> tuple[float, dict[str, float | None]]:
    """Return (composite danger, per-factor weighted contributions).

    ``crime_pct`` may be NaN for neighbourhoods with no census population
    (Stanley Park, Musqueam — PRD §12 Q3). Those hexes are scored from the
    remaining factors with the weights renormalized, and the crime contribution
    is reported as ``None`` ("no data"), never as zero ("safe").
    """
    dark_pen = (1.0 - lighting_pct) if is_night else 0.0
    empty_pen = (1.0 - open_venue_pct) if is_night else 0.0

    if isinstance(crime_pct, float) and math.isnan(crime_pct):
        rest = w.dark * dark_pen + w.empty * empty_pen + w.collision * collision_pct
        denom = 1.0 - w.crime
        danger = rest / denom if denom > 0 else 0.0
        factors: dict[str, float | None] = {
            "crime": None,
            "dark": w.dark * dark_pen,
            "empty": w.empty * empty_pen,
            "collision": w.collision * collision_pct,
        }
        return danger, factors

    factors = {
        "crime": w.crime * crime_pct,
        "dark": w.dark * dark_pen,
        "empty": w.empty * empty_pen,
        "collision": w.collision * collision_pct,
    }
    return sum(factors.values()), factors


@dataclass
class HexSurface:
    """Per-hex danger surface for a given hour.

    "Eyes on the street" at hour t is ``max(open_venue_pct, transit_pct[t])``
    (§5.3): a street with a frequent night bus is not empty even with every
    venue closed, and vice versa — the stronger signal wins rather than the
    two diluting each other.
    """

    hour: int
    sun: SunTimes
    is_night: bool
    danger: dict[str, float]
    factors: dict[str, dict[str, float]]
    raw: dict[str, dict[str, float]]  # h3 -> per-layer values incl. transit/eyes
    meta: dict[str, dict] = field(default_factory=dict)  # h3 -> {neighbourhood, crime_count}
    transit24: dict[str, np.ndarray] = field(default_factory=dict)  # h3 -> hourly transit pct

    def get(self, h3_index: str, default: float = 0.0) -> float:
        return self.danger.get(h3_index, default)


def build_surface(
    hour: int = 12,
    cfg: config.ScoringConfig | None = None,
    on: date | None = None,
    layers: pd.DataFrame | None = None,
) -> HexSurface:
    cfg = cfg or config.DEFAULT_SCORING
    w = cfg.weights
    df = layers if layers is not None else load_layers()

    sun = sun_times(on)
    night = sun.is_night(hour)

    danger: dict[str, float] = {}
    factors: dict[str, dict[str, float]] = {}
    raw: dict[str, dict[str, float]] = {}
    meta: dict[str, dict] = {}
    transit24: dict[str, np.ndarray] = {}

    for row in df.itertuples(index=False):
        tvec = np.array([getattr(row, f"t{h}", 0.0) for h in range(24)])
        transit_now = float(tvec[hour])
        eyes = max(float(row.open_venue_pct), transit_now)  # §5.3
        d, f = composite_danger(row.crime_pct, row.collision_pct, row.lighting_pct, eyes, night, w)
        danger[row.h3] = d
        factors[row.h3] = f
        transit24[row.h3] = tvec
        raw[row.h3] = {
            "crime_pct": float(row.crime_pct),
            "collision_pct": float(row.collision_pct),
            "lighting_pct": float(row.lighting_pct),
            "open_venue_pct": float(row.open_venue_pct),
            "transit_pct": transit_now,
            "eyes_pct": eyes,
        }
        rate = getattr(row, "crime_rate_per_1k", float("nan"))
        meta[row.h3] = {
            "neighbourhood": getattr(row, "neighbourhood", None),
            "crime_count": int(getattr(row, "crime_count", 0)),
            "crime_scored": bool(getattr(row, "crime_scored", True)),
            "crime_rate_per_1k": None if pd.isna(rate) else round(float(rate), 1),
        }

    return HexSurface(
        hour=hour,
        sun=sun,
        is_night=night,
        danger=danger,
        factors=factors,
        raw=raw,
        meta=meta,
        transit24=transit24,
    )
