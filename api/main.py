"""FastAPI backend (PRD §7, milestones M2–M3).

    GET  /api/hexes?hour={0-23}   -> full city hex grid: composite danger,
                                     per-factor contributions, and raw layers,
                                     for the given hour (night vs day differs)
    POST /api/route               -> chosen route + alpha=0 baseline + stat line

The walk graph is annotated once with the four raw layer values; hour-dependent
danger is computed cheaply per request, so no per-hour re-annotation is needed.
"""

from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from core import config, routing, scoring
from core.solar import sun_times
from ingest.network import build_walk_graph

STATE: dict = {}
_HEX_CACHE: dict[int, list[dict]] = {}


@asynccontextmanager
async def lifespan(app: FastAPI):
    if not config.CRIME_HEXES_PARQUET.exists():
        raise RuntimeError(
            "crime_hexes.parquet missing — run `uv run python -m ingest.crime --download`"
        )
    layers = scoring.load_layers()
    graph = build_walk_graph()
    # Annotate once with raw layers (uses any hour just to reach surface.raw).
    base_surface = scoring.build_surface(hour=12, layers=layers)
    routing.annotate_edge_layers(graph, base_surface)

    STATE["graph"] = graph
    STATE["layers"] = layers
    yield
    STATE.clear()
    _HEX_CACHE.clear()


app = FastAPI(title="Safe Route Vancouver", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173",
                   "http://localhost:5180", "http://127.0.0.1:5180"],
    allow_methods=["*"],
    allow_headers=["*"],
)


def _weights_from(
    w_crime: float | None, w_dark: float | None, w_empty: float | None, w_collision: float | None
) -> config.Weights | None:
    """Custom weights if any override is supplied, else None (use defaults)."""
    if all(v is None for v in (w_crime, w_dark, w_empty, w_collision)):
        return None
    d = config.WEIGHTS.as_dict()
    return config.Weights.normalized(
        w_crime if w_crime is not None else d["crime"],
        w_dark if w_dark is not None else d["dark"],
        w_empty if w_empty is not None else d["empty"],
        w_collision if w_collision is not None else d["collision"],
    )


def _hex_payload(hour: int, weights: config.Weights | None = None) -> list[dict]:
    if weights is None and hour in _HEX_CACHE:
        return _HEX_CACHE[hour]
    cfg = config.ScoringConfig(weights=weights) if weights is not None else config.DEFAULT_SCORING
    surface = scoring.build_surface(hour=hour, cfg=cfg, layers=STATE["layers"])
    import math

    def _clean(v):  # JSON has no NaN; unscored values go out as null
        return None if v is None or (isinstance(v, float) and math.isnan(v)) else round(v, 4)

    out = []
    for h3, danger in surface.danger.items():
        meta = surface.meta[h3]
        out.append(
            {
                "h3": h3,
                "danger": round(danger, 4),
                "factors": {k: _clean(v) for k, v in surface.factors[h3].items()},
                "raw": {k: _clean(v) for k, v in surface.raw[h3].items()},
                "neighbourhood": meta["neighbourhood"],
                "crime_count": meta["crime_count"],
                "crime_scored": meta["crime_scored"],
                "crime_rate_per_1k": meta["crime_rate_per_1k"],
            }
        )
    if weights is None:  # only the default surface is cacheable
        _HEX_CACHE[hour] = out
    return out


@app.get("/api/hexes")
def get_hexes(
    hour: int = Query(12, ge=0, le=23),
    w_crime: float | None = Query(None, ge=0),
    w_dark: float | None = Query(None, ge=0),
    w_empty: float | None = Query(None, ge=0),
    w_collision: float | None = Query(None, ge=0),
):
    sun = sun_times()
    weights = _weights_from(w_crime, w_dark, w_empty, w_collision)
    return {
        "hour": hour,
        "sunrise": round(sun.sunrise, 2),
        "sunset": round(sun.sunset, 2),
        "is_night": sun.is_night(hour),
        "weights": (weights or config.WEIGHTS).as_dict(),
        "hexes": _hex_payload(hour, weights),
    }


class RouteRequest(BaseModel):
    origin: tuple[float, float] = Field(..., description="[lat, lng]")
    destination: tuple[float, float] = Field(..., description="[lat, lng]")
    alpha: float = Field(config.ALPHA_DEFAULT, ge=config.ALPHA_MIN, le=config.ALPHA_MAX)
    hour: int = Field(12, ge=0, le=23)
    weights: dict[str, float] | None = Field(None, description="dev weight overrides")


# Generous city bounds + max snap distance for friendly rejection of clicks in
# the harbour / ocean / outside Vancouver (which would otherwise snap silently
# to the nearest shore node and return a confident-looking nonsense route).
from ingest.crime import VANCOUVER_BBOX

MAX_SNAP_M = 250.0


def _validate_endpoint(name: str, lat: float, lng: float) -> None:
    lo, la, hi, ha = VANCOUVER_BBOX
    if not (lo <= lng <= hi and la <= lat <= ha):
        raise HTTPException(
            status_code=422,
            detail=f"{name} is outside Vancouver — this router only covers the city proper",
        )
    _, snap_m = routing.nearest_node_with_distance(STATE["graph"], lat, lng)
    if snap_m > MAX_SNAP_M:
        raise HTTPException(
            status_code=422,
            detail=f"{name} is {snap_m:.0f} m from the nearest walkable street — "
            "try a point on land",
        )


@app.post("/api/route")
def post_route(req: RouteRequest):
    sun = sun_times()
    is_night = sun.is_night(req.hour)
    _validate_endpoint("Start", *req.origin)
    _validate_endpoint("Destination", *req.destination)
    w = None
    if req.weights:
        d = config.WEIGHTS.as_dict()
        w = config.Weights.normalized(
            *(req.weights.get(k, d[k]) for k in ("crime", "dark", "empty", "collision"))
        )
    try:
        result = routing.route_with_baseline(
            STATE["graph"], tuple(req.origin), tuple(req.destination),
            req.alpha, is_night=is_night, hour=req.hour, w=w,
        )
    except Exception as exc:
        raise HTTPException(status_code=422, detail=f"routing failed: {exc}") from exc
    result["hour"] = req.hour
    result["is_night"] = is_night
    return result


@app.get("/api/health")
def health():
    return {"status": "ok", "hexes": len(STATE.get("layers", []))}
