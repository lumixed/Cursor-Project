"""M3 — Street lighting layer (PRD §5.2, §12 Q1).

Downloads City of Vancouver ``street-lighting-poles`` (Opendatasoft, no key) and
derives a per-hex lighting metric = percentile-ranked pole density. Higher
``lighting_pct`` = better lit; the night darkness penalty is ``1 - lighting_pct``.

    uv run python -m ingest.lighting --download
    uv run python -m ingest.lighting --src data/raw/street_lighting_poles.geojson

Writes ``data/processed/lighting_hexes.parquet`` (h3, lighting_pct).

§12 Q1: the ingester prints any lamp/fixture-type field it finds; if one exists
and is populated, this is where LED / high-output fixtures could be up-weighted.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import h3
import numpy as np
import pandas as pd

from core import config
from ingest import geo

# Below this much walkable street in a hex, "poles per 100m" is too noisy to
# trust (parks, water edges, industrial gaps) — treat lighting as neutral there
# rather than manufacturing a bright or dark reading.
MIN_STREET_M = 40.0

LIGHTING_EXPORT_URL = (
    "https://opendata.vancouver.ca/api/explore/v2.1/catalog/datasets/"
    "street-lighting-poles/exports/geojson?limit=-1"
)
DEFAULT_GEOJSON = "street_lighting_poles.geojson"

# Candidate fields that might describe the luminaire (checked, reported).
LAMP_FIELD_CANDIDATES = ("lamp_type", "fixture", "fixture_type", "luminaire", "type", "wattage")


def download_lighting(dest: Path) -> Path:
    import requests

    headers = {"User-Agent": "safe-route-yvr/0.1 (personal portfolio project)"}
    resp = requests.get(LIGHTING_EXPORT_URL, headers=headers, timeout=180)
    resp.raise_for_status()
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(resp.content)
    print(f"downloaded {len(resp.content)/1e6:.1f} MB -> {dest}")
    return dest


def load_pole_points(src: Path) -> pd.DataFrame:
    gj = json.loads(src.read_text())
    feats = gj.get("features", [])
    lats, lngs = [], []
    props_keys = set()
    for f in feats:
        geom = f.get("geometry") or {}
        if geom.get("type") != "Point":
            continue
        lng, lat = geom["coordinates"][:2]
        lats.append(lat)
        lngs.append(lng)
        props_keys.update((f.get("properties") or {}).keys())

    # §12 Q1: report any luminaire descriptor present in the schema.
    found = [k for k in props_keys if k.lower() in LAMP_FIELD_CANDIDATES]
    print(f"pole properties: {sorted(props_keys)}")
    print(f"lamp/fixture fields present: {found or 'NONE — cannot weight by output; noted'}")

    return pd.DataFrame({"lat": lats, "lng": lngs})


def _street_length_per_hex(res: int) -> pd.Series:
    """Metres of walkable street within each hex, from the OSMnx walk graph.

    Each edge's length is split across the hexes its sample points fall in, so a
    long edge spanning hexes contributes proportionally. This is the denominator
    that turns a raw pole count into "poles per 100 m of street" (PRD §5.2).
    """
    import h3
    import numpy as np

    from core.routing import _edge_points
    from ingest.network import build_walk_graph

    graph = build_walk_graph()
    nodes = graph.nodes
    acc: dict[str, float] = {}
    for u, v, attrs in graph.edges(data=True):
        length = attrs.get("length", 0.0)
        if not length:
            continue
        pts = _edge_points(nodes[u], nodes[v], attrs)
        share = length / len(pts)
        for la, lo in pts:
            cell = h3.latlng_to_cell(la, lo, res)
            acc[cell] = acc.get(cell, 0.0) + share
    return pd.Series(acc, dtype=float)


def build_lighting_hexes(src: Path, cfg: config.ScoringConfig | None = None) -> pd.DataFrame:
    cfg = cfg or config.DEFAULT_SCORING
    res = cfg.h3_resolution
    hexes = geo.canonical_hexes()
    poles = load_pole_points(src)

    pole_cells = pd.Series([h3.latlng_to_cell(la, lo, res) for la, lo in zip(poles["lat"], poles["lng"])])
    counts = pole_cells.value_counts()
    hexes["pole_count"] = hexes["h3"].map(counts).fillna(0).astype(float)

    street_m = _street_length_per_hex(res)
    hexes["street_m"] = hexes["h3"].map(street_m).fillna(0.0)

    # Poles per 100 m of walkable street — the illumination density you'd
    # actually experience, not just how many poles the hex happens to contain.
    ppl = hexes["pole_count"] / (hexes["street_m"] / 100.0)
    enough = hexes["street_m"] >= MIN_STREET_M
    # Neutral fill for street-sparse hexes so they neither penalise nor reward.
    ppl = ppl.where(enough, other=ppl[enough].median())
    hexes["lighting_pct"] = geo.percentile_rank(ppl.to_numpy())
    return hexes[["h3", "lighting_pct"]]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="M3 lighting layer")
    ap.add_argument("--src", type=Path, default=None)
    ap.add_argument("--download", action="store_true")
    ap.add_argument("--out", type=Path, default=config.LIGHTING_HEXES_PARQUET)
    args = ap.parse_args(argv)

    src = args.src
    if args.download:
        src = download_lighting(config.DATA_RAW / DEFAULT_GEOJSON)
    if src is None or not src.exists():
        print("provide --src <geojson> or --download")
        return 2

    df = build_lighting_hexes(src)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    df.to_parquet(args.out, index=False)
    print(
        f"wrote {len(df)} hexes -> {args.out}  "
        f"(lighting_pct range [{df.lighting_pct.min():.3f}, {df.lighting_pct.max():.3f}])"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
