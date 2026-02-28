"""M3 — Census population denominator (PRD §5.5, §12 Q3).

Parses the City of Vancouver *Census Local Area Profiles 2016* CSV (a custom
StatCan order for the City's 22 local planning areas) and writes population per
VPD neighbourhood to ``data/processed/census_population.parquet``.

Resolution rationale: the violent-crime layer is neighbourhood-resolution, so a
neighbourhood-level denominator is the *matching* precision. Using StatCan
dissemination areas would assert sub-neighbourhood detail the crime data cannot
support. 2016 is the newest edition the City publishes in this form; the
vintage is documented in the README (the §5.5 caveat — residential population
misses commuters/visitors — dwarfs five years of drift).

Provenance / access: the full file lives on the City's legacy server behind a
Cloudflare browser check, so it cannot be fetched by a plain script:

    https://webtransfer.vancouver.ca/opendata/csv/CensusLocalAreaProfiles2016.csv

``data/raw/census_local_area_2016_population.csv`` is a trimmed extract (header
+ total-population row only, provenance comments at top). This module parses
either the trimmed extract or the full official CSV identically.

Name mapping: CoV local areas match VPD neighbourhoods 1:1 except
``Downtown`` ↔ ``Central Business District`` and ``Arbutus-Ridge`` ↔
``Arbutus Ridge``. Two VPD neighbourhoods have **no census area** — Stanley
Park and Musqueam — and are deliberately left unmatched so downstream code
masks them as "no data" rather than scoring them against a ~zero denominator
(PRD §12 Q3).

    uv run python -m ingest.census
"""

from __future__ import annotations

import argparse
import csv
import re
from pathlib import Path

import pandas as pd

from core import config

# Prefer a user-refreshed copy in data/raw; fall back to the packaged extract.
# The extract IS committed (unlike all other raw data) because it is 974 bytes,
# cannot be fetched by script (Cloudflare), and StatCan's terms permit
# reproduction with credit — reproducibility wins here.
_PACKAGED = Path(__file__).parent / "assets" / "census_local_area_2016_population.csv"
_RAW = config.DATA_RAW / "census_local_area_2016_population.csv"
DEFAULT_SRC = _RAW if _RAW.exists() else _PACKAGED
CENSUS_POPULATION_PARQUET = config.DATA_PROCESSED / "census_population.parquet"

# CoV local-area name -> VPD neighbourhood name (only where they differ).
COV_TO_VPD = {
    "Downtown": "Central Business District",
    "Arbutus-Ridge": "Arbutus Ridge",
}

# Columns in the profile CSV that are not local areas.
NON_AREA_COLS = {"ID", "Variable", "Vancouver CSD", "Vancouver CMA"}

_TOTAL_POP_RE = re.compile(r"^\s*Total - Age groups", re.IGNORECASE)


def parse_population(src: Path) -> pd.Series:
    """Population per VPD neighbourhood name, from the profiles CSV.

    Handles both the full official file and the trimmed extract: skips comment
    lines, locates the ``ID,Variable,...`` header, then the total-population row.
    """
    lines = [ln for ln in src.read_text().splitlines() if not ln.startswith("#")]
    header_i = next(i for i, ln in enumerate(lines) if ln.startswith("ID,Variable"))
    header = next(csv.reader([lines[header_i]]))

    pop_row = None
    for line in lines[header_i + 1 :]:
        row = next(csv.reader([line]))
        if len(row) >= 2 and _TOTAL_POP_RE.match(row[1]):
            pop_row = row
            break
    if pop_row is None:
        raise ValueError(f"no 'Total - Age groups' row found in {src}")

    out: dict[str, int] = {}
    for name, value in zip(header, pop_row, strict=False):
        name = name.strip()
        if name in NON_AREA_COLS or not name:
            continue
        vpd_name = COV_TO_VPD.get(name, name)
        out[vpd_name] = int(value.replace(",", "").strip())
    if len(out) != 22:
        raise ValueError(f"expected 22 local areas, parsed {len(out)}: {sorted(out)}")
    return pd.Series(out, name="population")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="M3 census population denominator")
    ap.add_argument("--src", type=Path, default=DEFAULT_SRC)
    ap.add_argument("--out", type=Path, default=CENSUS_POPULATION_PARQUET)
    args = ap.parse_args(argv)

    if not args.src.exists():
        print(f"missing {args.src} — see module docstring for the (browser-gated) source")
        return 2

    pop = parse_population(args.src)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    pop.rename_axis("neighbourhood").reset_index().to_parquet(args.out, index=False)
    print(f"wrote {len(pop)} neighbourhood populations -> {args.out}")
    print(f"  city total (22 areas): {pop.sum():,}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
