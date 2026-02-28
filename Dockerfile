# Safe Route Vancouver — single image serving the API.
#
# Note on data: the ingested layers (data/processed/*.parquet and the cached
# walk graph) are NOT baked in. They are large, derived, and licensed by their
# publishers, so the image expects them mounted at /app/data — see the README's
# deployment notes. The API refuses to start without them rather than serving
# an empty map.
#
#   docker build -t safe-route-yvr .
#   docker run -p 8000:8000 -v "$PWD/data:/app/data:ro" safe-route-yvr

FROM python:3.11-slim AS base

# geopandas/shapely/pyproj wheels are manylinux, but osmnx still wants a couple
# of system libs at runtime.
RUN apt-get update \
    && apt-get install -y --no-install-recommends libexpat1 curl \
    && rm -rf /var/lib/apt/lists/*

COPY --from=ghcr.io/astral-sh/uv:latest /uv /usr/local/bin/uv

WORKDIR /app

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1

# Dependencies first so edits to the source don't invalidate the layer.
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev

COPY core/ ./core/
COPY api/ ./api/
COPY ingest/ ./ingest/
COPY analysis/ ./analysis/

RUN useradd --create-home --uid 10001 app && chown -R app:app /app
USER app

ENV PATH="/app/.venv/bin:$PATH" \
    SAFEROUTE_LOG_LEVEL=INFO

EXPOSE 8000

# Startup loads the graph and annotates every edge (~7 s locally, slower on a
# small instance), so give it room before the first health check counts.
HEALTHCHECK --interval=30s --timeout=5s --start-period=120s --retries=3 \
    CMD curl -fsS http://localhost:8000/api/health || exit 1

CMD ["sh", "-c", "uvicorn api.main:app --host 0.0.0.0 --port ${PORT:-8000}"]
