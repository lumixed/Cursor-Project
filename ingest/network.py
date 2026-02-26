"""Street network ingestion (PRD §5.6, milestone M1).

Downloads the OSMnx walking network for the City of Vancouver and caches it as
GraphML in ``data/processed/``. ~30-50k nodes, comfortably in NetworkX range;
no routing database needed.

    uv run python -m ingest.network            # build + cache
    uv run python -m ingest.network --force    # rebuild
"""

from __future__ import annotations

import argparse
from pathlib import Path

from core import config


def build_walk_graph(force: bool = False):
    """Return the Vancouver walking graph, loading from cache when possible."""
    import osmnx as ox

    path = config.WALK_GRAPH_PATH
    if path.exists() and not force:
        return ox.load_graphml(path)

    graph = ox.graph_from_place(config.PLACE_NAME, network_type="walk")
    path.parent.mkdir(parents=True, exist_ok=True)
    ox.save_graphml(graph, path)
    return graph


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Build the Vancouver walk graph")
    ap.add_argument("--force", action="store_true", help="rebuild even if cached")
    args = ap.parse_args(argv)

    graph = build_walk_graph(force=args.force)
    print(
        f"walk graph: {graph.number_of_nodes()} nodes, "
        f"{graph.number_of_edges()} edges -> {config.WALK_GRAPH_PATH}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
