"""Temporal backtest of the collision risk surface.

Does the KDE risk surface actually predict *future* collisions, or is it just
describing the past? We can only test this on the collision layer — it is the
one danger input with real coordinates AND real years (violent crime is
redacted to neighbourhood-level with no usable timestamp, so it cannot be
backtested spatially).

Method (a clean temporal hold-out, no leakage):
  1. Split collisions by year: train = 2003–2020, test = 2021–2025.
  2. Build the KDE surface from TRAIN points only, evaluated at hex centroids.
  3. Ask: do the hexes the surface calls "high risk" contain the TEST-period
     collisions it never saw?

Reported:
  * ROC AUC (hex positive if it saw ≥1 test collision) — skill vs 0.5 chance.
  * Capture/lift — what share of held-out collisions fall in the top X% of
    hexes by predicted risk (vs X% for chance). This is the legible statement.
  * Spearman correlation between predicted density and actual test counts.

    uv run python -m analysis.backtest_collisions

Writes ``data/processed/backtest_collisions.png``.
"""

from __future__ import annotations

from pathlib import Path

import h3
import numpy as np
import pandas as pd
from scipy.stats import rankdata, spearmanr

from core import config
from ingest import geo
from ingest.collisions import COLLISION_TYPES
from ingest.crime import VANCOUVER_BBOX, _read_any

TRAIN_MAX_YEAR = 2020
TEST_YEARS = (2021, 2025)  # inclusive; 2026 excluded as a partial year


def _load_collisions_with_year(src: Path) -> pd.DataFrame:
    df = _read_any(src)
    sub = df[df["TYPE"].astype(str).str.strip().isin(COLLISION_TYPES)].copy()
    x = pd.to_numeric(sub["X"], errors="coerce")
    y = pd.to_numeric(sub["Y"], errors="coerce")
    yr = pd.to_numeric(sub["YEAR"], errors="coerce")
    ok = x.notna() & y.notna() & (x != 0) & (y != 0) & yr.notna()
    lat, lng = geo.project_xy_to_latlng(x[ok].to_numpy(), y[ok].to_numpy())
    lo, la, hi, ha = VANCOUVER_BBOX
    inside = (lng >= lo) & (lng <= hi) & (lat >= la) & (lat <= ha)
    return pd.DataFrame({"lat": lat[inside], "lng": lng[inside], "year": yr[ok].to_numpy()[inside]})


def _auc(scores: np.ndarray, labels: np.ndarray) -> float:
    """ROC AUC via the Mann–Whitney rank statistic (no sklearn)."""
    pos = labels > 0
    n_pos, n_neg = int(pos.sum()), int((~pos).sum())
    if n_pos == 0 or n_neg == 0:
        return float("nan")
    ranks = rankdata(scores)
    return (ranks[pos].sum() - n_pos * (n_pos + 1) / 2) / (n_pos * n_neg)


def backtest(src: Path, bandwidth_m: float = config.KDE_BANDWIDTH_COLLISIONS_M) -> dict:
    coll = _load_collisions_with_year(src)
    train = coll[coll["year"] <= TRAIN_MAX_YEAR]
    test = coll[(coll["year"] >= TEST_YEARS[0]) & (coll["year"] <= TEST_YEARS[1])]

    hexes = geo.canonical_hexes()
    res = config.H3_RESOLUTION

    # Predicted risk: KDE from TRAIN points at each hex centroid.
    pred = geo.kde_density_at(
        train["lat"].to_numpy(),
        train["lng"].to_numpy(),
        hexes["lat"].to_numpy(),
        hexes["lng"].to_numpy(),
        bandwidth_m=bandwidth_m,
    )
    # Actual: test collisions binned to hexes.
    test_cells = pd.Series(
        [h3.latlng_to_cell(la, lo, res) for la, lo in zip(test["lat"], test["lng"], strict=True)]
    )
    test_count = hexes["h3"].map(test_cells.value_counts()).fillna(0).to_numpy()

    auc = _auc(pred, test_count)
    rho, _ = spearmanr(pred, test_count)

    # Capture / lift: order hexes by predicted risk, accumulate test collisions.
    order = np.argsort(-pred)
    cum_collisions = np.cumsum(test_count[order]) / test_count.sum()
    frac_hexes = np.arange(1, len(order) + 1) / len(order)

    def capture_at(frac: float) -> float:
        idx = int(frac * len(order)) - 1
        return float(cum_collisions[max(idx, 0)])

    return {
        "n_train": len(train),
        "n_test": len(test),
        "auc": auc,
        "spearman": float(rho),
        "capture": {p: capture_at(p) for p in (0.05, 0.10, 0.20, 0.30)},
        "frac_hexes": frac_hexes,
        "cum_collisions": cum_collisions,
    }


def render(res: dict, out: Path) -> None:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    fig, ax = plt.subplots(figsize=(7, 6))
    ax.plot(
        res["frac_hexes"] * 100,
        res["cum_collisions"] * 100,
        color="#1f9e89",
        lw=2.5,
        label=f"KDE risk surface (AUC {res['auc']:.3f})",
    )
    ax.plot([0, 100], [0, 100], color="#888", ls="--", lw=1.2, label="chance (random hex order)")
    for p in (0.10, 0.20):
        ax.axvline(p * 100, color="#ccc", lw=0.8, zorder=0)
    ax.set_xlabel("top X% of hexes by predicted risk (2003–2020 collisions)")
    ax.set_ylabel("% of held-out 2021–2025 collisions captured")
    ax.set_title(
        "Collision surface — temporal backtest\n"
        f"top 10% of hexes capture {res['capture'][0.10] * 100:.0f}% of the next years' collisions"
    )
    ax.legend(loc="lower right")
    ax.grid(alpha=0.2)
    fig.tight_layout()
    fig.savefig(out, dpi=120)
    print(f"wrote {out}")


def main() -> int:
    src = config.DATA_RAW / "crimedata_csv_all_years.zip"
    if not src.exists():
        print(f"missing {src} — run `uv run python -m ingest.crime --download` first")
        return 2
    res = backtest(src)
    print(f"train collisions (≤{TRAIN_MAX_YEAR}): {res['n_train']:,}")
    print(f"test collisions  ({TEST_YEARS[0]}–{TEST_YEARS[1]}): {res['n_test']:,}")
    print(f"ROC AUC:  {res['auc']:.3f}   (0.5 = no skill)")
    print(f"Spearman: {res['spearman']:.3f}")
    for p, c in res["capture"].items():
        print(f"  top {int(p * 100):>2d}% of hexes capture {c * 100:5.1f}% of held-out collisions")
    render(res, config.DATA_PROCESSED / "backtest_collisions.png")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
