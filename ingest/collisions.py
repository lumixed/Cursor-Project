"""M3 — Pedestrian/cyclist collision layer (PRD §5.4, §6.2).

Uses the ``Vehicle Collision or Pedestrian Struck`` records that are ALREADY in
the VPD open-data file — they carry real X/Y coordinates and real hours (unlike
the redacted violent-crime records), so no ICBC download or geocoding is needed.
This is the layer that gets the honest Gaussian-KDE-to-hex treatment of §6.2.

    uv run python -m ingest.collisions            # uses data/raw/crimedata_csv_all_years.zip
    uv run python -m ingest.collisions --src <zip>

Writes ``data/processed/collision_hexes.parquet`` (h3, collision_pct).
"""

from __future__ import annotations

import argparse
from pathlib import Path

import pandas as pd

from core import config
from ingest import geo
from ingest.crime import VANCOUVER_BBOX, VPD_DEFAULT_ZIP, _read_any, _type_column

COLLISION_TYPES = {
    "Vehicle Collision or Pedestrian Struck (with Injury)",
    "Vehicle Collision or Pedestrian Struck (with Fatality)",
}


def load_collision_points(src: Path) -> pd.DataFrame:
    df = _read_any(src)
    tcol = _type_column(df)
    sub = df[df[tcol].astype(str).str.strip().isin(COLLISION_TYPES)].copy()
    x = pd.to_numeric(sub["X"], errors="coerce")
    y = pd.to_numeric(sub["Y"], errors="coerce")
    ok = x.notna() & y.notna() & (x != 0) & (y != 0)
    lat, lng = geo.project_xy_to_latlng(x[ok].to_numpy(), y[ok].to_numpy())
    lo, la, hi, ha = VANCOUVER_BBOX[0], VANCOUVER_BBOX[1], VANCOUVER_BBOX[2], VANCOUVER_BBOX[3]
    inside = (lng >= lo) & (lng <= hi) & (lat >= la) & (lat <= ha)
    return pd.DataFrame({"lat": lat[inside], "lng": lng[inside]})


def build_collision_hexes(src: Path) -> pd.DataFrame:
    hexes = geo.canonical_hexes()
    pts = load_collision_points(src)
    density = geo.kde_density_at(
        pts["lat"].to_numpy(),
        pts["lng"].to_numpy(),
        hexes["lat"].to_numpy(),
        hexes["lng"].to_numpy(),
        bandwidth_m=config.KDE_BANDWIDTH_COLLISIONS_M,
    )
    hexes["collision_density"] = density
    hexes["collision_pct"] = geo.percentile_rank(density)
    return hexes[["h3", "collision_pct"]]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="M3 collision layer")
    ap.add_argument("--src", type=Path, default=config.DATA_RAW / VPD_DEFAULT_ZIP)
    ap.add_argument("--out", type=Path, default=config.COLLISION_HEXES_PARQUET)
    args = ap.parse_args(argv)

    df = build_collision_hexes(args.src)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    df.to_parquet(args.out, index=False)
    print(
        f"wrote {len(df)} hexes -> {args.out}  "
        f"(collision_pct range [{df.collision_pct.min():.3f}, {df.collision_pct.max():.3f}])"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
