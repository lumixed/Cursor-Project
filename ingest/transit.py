"""M3 — Transit service frequency by hour (PRD §5.3).

Parses the TransLink GTFS static feed and builds a per-hex, per-hour transit
activity surface: departures per stop per hour on a representative weekday,
KDE-smoothed (stops weighted by that hour's departures), percentile-ranked
within each hour.

The PRD is specific here: use **service frequency at the queried hour, not mere
stop presence** — a stop with 4 buses/hour at 23:00 is a fundamentally
different eyes-on-the-street signal from one with no night service. Percentile
ranking is therefore done per-hour, so "high" always means "high for this time
of day".

Data: TransLink GTFS static, https://gtfs-static.translink.ca/gtfs/google_transit.zip
(updated weekly; no key required). Attribution: route and schedule data
© TransLink. This project is personal and non-commercial.

    uv run python -m ingest.transit           # uses data/raw/google_transit.zip
    uv run python -m ingest.transit --download

Writes ``data/processed/transit_hexes.parquet`` (long: h3, hour, transit_pct).
"""

from __future__ import annotations

import argparse
import io
import zipfile
from pathlib import Path

import numpy as np
import pandas as pd

from core import config
from ingest import geo

GTFS_URL = "https://gtfs-static.translink.ca/gtfs/google_transit.zip"
DEFAULT_ZIP = config.DATA_RAW / "google_transit.zip"
TRANSIT_HEXES_PARQUET = config.TRANSIT_HEXES_PARQUET

# Weekday used as the representative service day (calendar.txt column).
SERVICE_DAY = "wednesday"


def download_gtfs(dest: Path) -> Path:
    import requests

    headers = {"User-Agent": "safe-route-yvr/0.1 (personal portfolio project)"}
    with requests.get(GTFS_URL, headers=headers, timeout=300, stream=True) as resp:
        resp.raise_for_status()
        body = resp.content
    if body[:2] != b"PK":
        raise RuntimeError(f"expected a zip, got first bytes {body[:16]!r}")
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(body)
    print(f"downloaded {len(body) / 1e6:.1f} MB -> {dest}")
    return dest


def _read(zf: zipfile.ZipFile, name: str, **kw) -> pd.DataFrame:
    return pd.read_csv(io.BytesIO(zf.read(name)), **kw)


def gtfs_hour(t: str) -> int | None:
    """GTFS times can exceed 24:00 (25:30 = 1:30am next day) — wrap to 0-23."""
    try:
        return int(str(t).split(":", 1)[0]) % 24
    except (ValueError, TypeError):
        return None


def stop_departures_by_hour(src: Path) -> pd.DataFrame:
    """Departures per (stop lat, lng, hour) on the representative weekday."""
    with zipfile.ZipFile(src) as zf:
        calendar = _read(zf, "calendar.txt")
        trips = _read(zf, "trips.txt", usecols=["trip_id", "service_id"], dtype=str)
        stops = _read(
            zf, "stops.txt", usecols=["stop_id", "stop_lat", "stop_lon"], dtype={"stop_id": str}
        )
        stop_times = _read(
            zf,
            "stop_times.txt",
            usecols=["trip_id", "departure_time", "stop_id"],
            dtype=str,
        )

    service_ids = set(calendar.loc[calendar[SERVICE_DAY] == 1, "service_id"].astype(str))
    weekday_trips = set(trips.loc[trips["service_id"].isin(service_ids), "trip_id"])
    st = stop_times[stop_times["trip_id"].isin(weekday_trips)].copy()
    print(
        f"{len(service_ids)} weekday services, {len(weekday_trips):,} trips, {len(st):,} stop events"
    )

    st["hour"] = st["departure_time"].map(gtfs_hour)
    st = st.dropna(subset=["hour"])
    st["hour"] = st["hour"].astype(int)

    freq = st.groupby(["stop_id", "hour"]).size().rename("departures").reset_index()
    out = freq.merge(stops, on="stop_id", how="inner").rename(
        columns={"stop_lat": "lat", "stop_lon": "lng"}
    )
    return out[["lat", "lng", "hour", "departures"]]


def build_transit_hexes(src: Path) -> pd.DataFrame:
    hexes = geo.canonical_hexes()
    dep = stop_departures_by_hour(src)

    frames = []
    for hour in range(24):
        sub = dep[dep["hour"] == hour]
        if sub.empty or sub["departures"].sum() == 0:
            pct = np.zeros(len(hexes))
        else:
            density = geo.kde_density_at(
                sub["lat"].to_numpy(),
                sub["lng"].to_numpy(),
                hexes["lat"].to_numpy(),
                hexes["lng"].to_numpy(),
                weights=sub["departures"].to_numpy(),
            )
            # Scale density by total volume before ranking? No — rank within
            # the hour (PRD: frequency *at the queried hour*), so "high" means
            # high relative to the city at that time of day.
            pct = geo.percentile_rank(density)
        frames.append(pd.DataFrame({"h3": hexes["h3"], "hour": hour, "transit_pct": pct}))
        print(
            f"hour {hour:02d}: {len(sub):,} active stops, {int(sub['departures'].sum()):,} departures"
        )

    return pd.concat(frames, ignore_index=True)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="M3 transit frequency layer")
    ap.add_argument("--src", type=Path, default=DEFAULT_ZIP)
    ap.add_argument("--download", action="store_true")
    ap.add_argument("--out", type=Path, default=TRANSIT_HEXES_PARQUET)
    args = ap.parse_args(argv)

    src = args.src
    if args.download:
        src = download_gtfs(DEFAULT_ZIP)
    if not src.exists():
        print(f"missing {src} — run with --download")
        return 2

    df = build_transit_hexes(src)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    df.to_parquet(args.out, index=False)
    print(f"wrote {len(df)} rows ({df.h3.nunique()} hexes x 24h) -> {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
