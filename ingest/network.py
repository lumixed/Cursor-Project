"""Street network ingestion (PRD §5.6, milestone M1).

Downloads the OSMnx walking network for the City of Vancouver and caches it in
``data/processed/``. ~57k nodes / 171k edges, comfortably in NetworkX range; no
routing database needed.

    uv run python -m ingest.network            # build + cache
    uv run python -m ingest.network --force    # rebuild

**Two cache formats, on purpose.** GraphML is the portable, inspectable source
of truth, but parsing 67 MB of XML costs ~1.1 GB of transient memory — five
times the size of the resulting graph, and enough to OOM-kill a 1 GB container
at startup. So a pickle of the same graph is written alongside it and preferred
at load time, which drops the peak to roughly the graph's own footprint and
loads several times faster.

The pickle is a derived cache, never a distribution format: it is only ever
read from ``data/processed/`` (which this project generates itself, and never
commits), and any failure to load it falls back to the GraphML.
"""

from __future__ import annotations

import argparse
import pickle

from core import config


def _load_pickle(path):
    """Load the fast-path graph, or return None if it is missing/unusable."""
    if not path.exists():
        return None
    try:
        with path.open("rb") as fh:
            return pickle.load(fh)
    except Exception as exc:  # stale pickle from another library version, etc.
        print(f"walk graph pickle unusable ({exc}); falling back to GraphML")
        return None


def _save_pickle(graph, path) -> None:
    """Write the fast-path cache next to the GraphML, atomically."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".pkl.tmp")
    with tmp.open("wb") as fh:
        pickle.dump(graph, fh, protocol=pickle.HIGHEST_PROTOCOL)
    tmp.replace(path)


def build_walk_graph(force: bool = False):
    """Return the Vancouver walking graph, loading from cache when possible.

    Order: pickle (cheap) -> GraphML (expensive, then write the pickle) ->
    download from OpenStreetMap.
    """
    pkl = config.WALK_GRAPH_PICKLE
    path = config.WALK_GRAPH_PATH

    if not force:
        graph = _load_pickle(pkl)
        if graph is not None:
            return graph

        if path.exists():
            import osmnx as ox

            graph = ox.load_graphml(path)
            _save_pickle(graph, pkl)  # so the next start skips the XML parser
            return graph

    import osmnx as ox

    graph = ox.graph_from_place(config.PLACE_NAME, network_type="walk")
    path.parent.mkdir(parents=True, exist_ok=True)
    ox.save_graphml(graph, path)
    _save_pickle(graph, pkl)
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
    print(f"  fast-load cache -> {config.WALK_GRAPH_PICKLE}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
