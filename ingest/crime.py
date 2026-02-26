"""M0 — Crime ingestion (PRD §5.1, §6.3, milestone M0).

Reads VPD GeoDASH open data and builds the violent-crime layer as a
**neighbourhood choropleth**, percentile-ranked, written to
``data/processed/crime_hexes.parquet``.

Why neighbourhood-level, not the KDE-on-points of PRD §6.2:
    In the open-data CSV every ``Offence Against a Person`` record is redacted to
    ``X=Y=0``, ``HUNDRED_BLOCK="OFFSET TO PROTECT PRIVACY"``, ``HOUR=0``. The FAQ
    confirms "No time or street location name will be provided for these
    offences." Violent crime is therefore available at neighbourhood resolution
    only (24 areas); there are no points to KDE. Smoothing neighbourhood
    centroids would fabricate sub-neighbourhood precision — exactly what §6.2
    was written to avoid — so we paint each neighbourhood's percentile-ranked
    rate flat across the hexes it covers, and disclose that resolution in the UI.

Neighbourhood geography is derived from the property-crime points in the SAME
file (they carry real coordinates AND the same 24 VPD neighbourhood labels), so
no external boundary file or name reconciliation is needed. Property crime is
used ONLY to place hexes into neighbourhoods; it never enters the risk score.

Runnable and idempotent:

    uv run python -m ingest.crime --download --render
    uv run python -m ingest.crime --src data/raw/crimedata_csv_all_years.zip

Acceptance (M0): parquet exists with one row per Vancouver hex and a
``crime_pct`` column in [0, 1]; a matplotlib render shows the expected
downtown-weighted concentration pattern.
"""

from __future__ import annotations

import argparse
import io
import sys
import zipfile
from pathlib import Path

import numpy as np
import pandas as pd
import h3  # h3 v4 API

from core import config

# VPD GeoDASH open-data download (PRD §5.1, §12 Q2).
#
# §12 Q2 answered: the "All Years / All Neighbourhoods" archive is served as a
# STATIC zip, so no browser automation or form POST is needed — a plain GET is
# scriptable and idempotent. (The interactive form POSTs back to /opendata/ via
# an image-input submit whose target is set by the site's main.js, but that
# script currently 404s and /opendata/ returns 405 to a direct POST, so the
# static archive is the reliable path.)
VPD_STATIC_ZIP_URL = (
    "https://geodash.vpd.ca/opendata/crimedata_download/crimedata_csv_all_years.zip"
)
VPD_DEFAULT_ZIP = "crimedata_csv_all_years.zip"

# VPD X/Y are UTM Zone 10N (EPSG:26910), metres. (0, 0) is the redaction/null
# sentinel used for person-offences and any un-geocoded record.
VPD_CRS_EPSG = 26910
WGS84_EPSG = 4326

# The violent-crime aggregate — the ONLY category that enters the score.
VIOLENT_TYPE = "Offence Against a Person"

# k for the hex -> neighbourhood assignment (majority vote of nearby labelled
# property-crime points). Odd, and large enough to be stable at boundaries.
NEIGHBOURHOOD_KNN = 25

# Generous City-of-Vancouver bounding box (lng_min, lat_min, lng_max, lat_max),
# used to drop the handful of records with corrupt coordinates that otherwise
# plant stray hexes well outside the city.
VANCOUVER_BBOX = (-123.28, 49.19, -123.02, 49.32)


# --- Download --------------------------------------------------------------


def download_vpd_zip(dest: Path) -> Path:
    """Download the VPD "all years / all neighbourhoods" crime archive.

    Idempotent for M0 — overwrites ``dest``. Returns the saved path.
    """
    import requests

    headers = {"User-Agent": "safe-route-yvr/0.1 (personal portfolio project)"}
    with requests.get(VPD_STATIC_ZIP_URL, headers=headers, timeout=180, stream=True) as resp:
        resp.raise_for_status()
        body = resp.content

    if body[:2] != b"PK":
        raise RuntimeError(
            f"expected a zip (PK header), got first bytes={body[:16]!r}. "
            f"The VPD archive URL may have moved — re-verify {VPD_STATIC_ZIP_URL}"
        )
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(body)
    print(f"downloaded {len(body)/1e6:.1f} MB -> {dest}")
    return dest


# --- Read + normalise ------------------------------------------------------


def _read_any(src: Path) -> pd.DataFrame:
    """Read a VPD crime CSV, or every CSV inside a downloaded zip."""
    if src.suffix.lower() == ".zip":
        with zipfile.ZipFile(src) as zf:
            csv_names = [n for n in zf.namelist() if n.lower().endswith(".csv")]
            if not csv_names:
                raise ValueError(f"no CSV found inside {src}")
            frames = [pd.read_csv(io.BytesIO(zf.read(n)), low_memory=False) for n in csv_names]
        return pd.concat(frames, ignore_index=True)
    return pd.read_csv(src, low_memory=False)


def _type_column(df: pd.DataFrame) -> str:
    for cand in ("TYPE", "Type", "type", "CATEGORY", "Category"):
        if cand in df.columns:
            return cand
    raise ValueError(f"no offence-type column found in: {list(df.columns)}")


def _project_xy_to_latlng(x: np.ndarray, y: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Project EPSG:26910 X/Y (metres) to WGS84 lat/lng."""
    from pyproj import Transformer

    tf = Transformer.from_crs(VPD_CRS_EPSG, WGS84_EPSG, always_xy=True)
    lng, lat = tf.transform(x, y)
    return np.asarray(lat), np.asarray(lng)


def load_geo_points(df: pd.DataFrame) -> pd.DataFrame:
    """Labelled points used to learn neighbourhood geography.

    Every record with a real location and a neighbourhood label — i.e. the
    non-redacted (mostly property) records. Returns columns ``neighbourhood,
    x, y`` (EPSG:26910 metres, kept for metric kNN) and ``lat, lng`` (WGS84),
    clipped to the city bounding box to drop corrupt coordinates.
    """
    x = pd.to_numeric(df["X"], errors="coerce")
    y = pd.to_numeric(df["Y"], errors="coerce")
    nb = df["NEIGHBOURHOOD"].astype(str).str.strip()
    ok = x.notna() & y.notna() & (x != 0) & (y != 0) & nb.notna() & (nb != "") & (nb != "nan")
    x, y, nb = x[ok].to_numpy(), y[ok].to_numpy(), nb[ok].to_numpy()

    lat, lng = _project_xy_to_latlng(x, y)
    lng_min, lat_min, lng_max, lat_max = VANCOUVER_BBOX
    inside = (lng >= lng_min) & (lng <= lng_max) & (lat >= lat_min) & (lat <= lat_max)
    return pd.DataFrame(
        {
            "neighbourhood": nb[inside],
            "x": x[inside],
            "y": y[inside],
            "lat": lat[inside],
            "lng": lng[inside],
        }
    )


def load_violent_counts(df: pd.DataFrame) -> pd.Series:
    """Violent-offence count per neighbourhood (the score input)."""
    tcol = _type_column(df)
    violent = df[df[tcol].astype(str).str.strip() == VIOLENT_TYPE].copy()
    if violent.empty:
        raise ValueError(f"no '{VIOLENT_TYPE}' rows found")
    nb = violent["NEIGHBOURHOOD"].astype(str).str.strip()
    nb = nb[(nb != "") & (nb != "nan")]
    return nb.value_counts()


# --- Hex grid + neighbourhood assignment -----------------------------------


def _study_hexes(geo: pd.DataFrame, res: int) -> tuple[list[str], np.ndarray, np.ndarray]:
    """All hexes covering the labelled-point footprint, grown by one ring.

    Returns (hex ids, centroid lat, centroid lng).
    """
    seed = {
        h3.latlng_to_cell(la, lo, res)
        for la, lo in zip(geo["lat"].to_numpy(), geo["lng"].to_numpy())
    }
    grown: set[str] = set()
    for cell in seed:
        grown.update(h3.grid_disk(cell, 1))
    hexes = sorted(grown)
    centroids = np.array([h3.cell_to_latlng(hx) for hx in hexes])
    return hexes, centroids[:, 0], centroids[:, 1]


def assign_neighbourhoods(
    hex_lat: np.ndarray,
    hex_lng: np.ndarray,
    geo: pd.DataFrame,
    k: int = NEIGHBOURHOOD_KNN,
) -> np.ndarray:
    """Assign each hex the majority neighbourhood of its k nearest labelled points.

    kNN runs in EPSG:26910 metres for correct distances.
    """
    from scipy.spatial import cKDTree

    tree = cKDTree(geo[["x", "y"]].to_numpy())
    from pyproj import Transformer

    tf = Transformer.from_crs(WGS84_EPSG, VPD_CRS_EPSG, always_xy=True)
    hx_x, hx_y = tf.transform(hex_lng, hex_lat)
    _, idx = tree.query(np.column_stack([hx_x, hx_y]), k=k)

    labels = geo["neighbourhood"].to_numpy()
    neigh = labels[idx]  # (n_hex, k)
    # Majority vote per row.
    out = np.empty(neigh.shape[0], dtype=object)
    for i, row in enumerate(neigh):
        vals, counts = np.unique(row, return_counts=True)
        out[i] = vals[counts.argmax()]
    return out


# --- Assemble the layer ----------------------------------------------------


def build_crime_hexes(src: Path, cfg: config.ScoringConfig | None = None) -> pd.DataFrame:
    cfg = cfg or config.DEFAULT_SCORING
    df = _read_any(src)

    geo = load_geo_points(df)
    violent = load_violent_counts(df)

    hexes, hlat, hlng = _study_hexes(geo, cfg.h3_resolution)
    hex_nb = assign_neighbourhoods(hlat, hlng, geo)

    # Per-capita normalisation (PRD §5.5): rank the *rate* per 1,000 residents,
    # not the raw count — raw counts just paint busy areas red for being busy.
    # Neighbourhoods with no census population (Stanley Park, Musqueam) are left
    # UNSCORED (NaN) so downstream renders them as "no data", not "safe" (§12 Q3).
    from ingest.census import CENSUS_POPULATION_PARQUET

    if CENSUS_POPULATION_PARQUET.exists():
        pop = (
            pd.read_parquet(CENSUS_POPULATION_PARQUET)
            .set_index("neighbourhood")["population"]
        )
        rate = (violent / pop * 1000.0).dropna()  # only census-matched areas
        nb_pct = rate.rank(pct=True)
        nb_rate = rate
    else:  # fallback: raw-count ranking (pre-census behaviour)
        print("census_population.parquet missing — falling back to raw-count ranking")
        nb_pct = violent.rank(pct=True)
        nb_rate = pd.Series(dtype=float)

    hex_nb_s = pd.Series(hex_nb)
    crime_pct = hex_nb_s.map(nb_pct).to_numpy()  # NaN where unscored
    crime_count = hex_nb_s.map(violent).fillna(0).to_numpy()
    crime_rate = hex_nb_s.map(nb_rate).to_numpy()

    return pd.DataFrame(
        {
            "h3": hexes,
            "lat": hlat,
            "lng": hlng,
            "neighbourhood": hex_nb,
            "crime_count": crime_count.astype(int),
            "crime_rate_per_1k": crime_rate,
            "crime_pct": crime_pct,
            "crime_scored": ~pd.isna(crime_pct),
        }
    )


def render_check(df: pd.DataFrame, out: Path) -> None:
    """Quick matplotlib scatter of hex centroids coloured by crime_pct."""
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    fig, ax = plt.subplots(figsize=(8, 8))
    sc = ax.scatter(df["lng"], df["lat"], c=df["crime_pct"], s=14, cmap="viridis")
    ax.set_title(
        f"Violent-offence rate (neighbourhood percentile) — {len(df)} hexes, "
        f"{df['neighbourhood'].nunique()} neighbourhoods"
    )
    ax.set_xlabel("lng")
    ax.set_ylabel("lat")
    ax.set_aspect("equal", adjustable="datalim")
    fig.colorbar(sc, ax=ax, label="crime_pct")
    fig.tight_layout()
    fig.savefig(out, dpi=110)
    print(f"wrote render -> {out}")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="M0 crime ingestion")
    ap.add_argument("--src", type=Path, default=None, help="VPD crime CSV or zip")
    ap.add_argument(
        "--download",
        action="store_true",
        help="download the VPD archive to data/raw/ first (network access)",
    )
    ap.add_argument("--out", type=Path, default=config.CRIME_HEXES_PARQUET)
    ap.add_argument("--render", action="store_true", help="also write a PNG check")
    args = ap.parse_args(argv)

    src = args.src
    if args.download:
        src = download_vpd_zip(config.DATA_RAW / VPD_DEFAULT_ZIP)
    if src is None:
        print("provide --src <file> or --download", file=sys.stderr)
        return 2
    if not src.exists():
        print(f"source not found: {src}", file=sys.stderr)
        return 2

    df = build_crime_hexes(src)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    df.to_parquet(args.out, index=False)
    print(
        f"wrote {len(df)} hexes across {df['neighbourhood'].nunique()} "
        f"neighbourhoods -> {args.out}  "
        f"(crime_pct range [{df.crime_pct.min():.3f}, {df.crime_pct.max():.3f}])"
    )

    if args.render:
        render_check(df, args.out.with_suffix(".png"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
