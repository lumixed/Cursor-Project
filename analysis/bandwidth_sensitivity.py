"""KDE bandwidth sensitivity for the collision surface (PRD §6.2).

The 300 m bandwidth was chosen to mirror the provider's positional offsetting,
not fitted to anything. This sweep re-runs the temporal backtest at several
bandwidths to check whether predictive skill is sensitive to that choice —
either the flat curve justifies 300 m, or a peak argues for revising it.

    uv run python -m analysis.bandwidth_sensitivity
"""

from __future__ import annotations

from analysis.backtest_collisions import backtest
from core import config

BANDWIDTHS_M = [100, 150, 300, 450, 600, 900]


def main() -> int:
    src = config.DATA_RAW / "crimedata_csv_all_years.zip"
    if not src.exists():
        print(f"missing {src} — run `uv run python -m ingest.crime --download` first")
        return 2

    print(f"{'bw (m)':>7} | {'AUC':>6} | {'top10% capture':>14} | {'top20% capture':>14}")
    print("-" * 52)
    for bw in BANDWIDTHS_M:
        r = backtest(src, bandwidth_m=bw)
        star = "  <- current" if bw == config.KDE_BANDWIDTH_COLLISIONS_M else ""
        print(
            f"{bw:>7} | {r['auc']:.3f} | {r['capture'][0.10] * 100:>13.1f}% "
            f"| {r['capture'][0.20] * 100:>13.1f}%{star}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
