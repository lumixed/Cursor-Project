"""Runtime settings for the API, read from the environment.

Kept separate from :mod:`core.config` on purpose: ``core.config`` holds *model*
tunables (weights, bandwidths, resolution) that belong to the science and are
identical everywhere, while this module holds *deployment* knobs that differ
between a laptop and a hosted environment.

    SAFEROUTE_CORS_ORIGINS   comma-separated allowed origins, or "*"
                             (default: the local Vite dev servers)
    SAFEROUTE_LOG_LEVEL      standard logging level name (default: INFO)
    SAFEROUTE_PRELOAD_HOURS  comma-separated hours to warm the hex cache at
                             startup (default: none — caches fill lazily)
"""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass, field

_DEV_ORIGINS = [
    "http://localhost:5173",
    "http://127.0.0.1:5173",
    "http://localhost:5180",
    "http://127.0.0.1:5180",
]


def _split_env(name: str) -> list[str] | None:
    raw = os.getenv(name, "").strip()
    if not raw:
        return None
    return [part.strip() for part in raw.split(",") if part.strip()]


@dataclass(frozen=True)
class Settings:
    cors_origins: list[str] = field(default_factory=lambda: list(_DEV_ORIGINS))
    log_level: str = "INFO"
    preload_hours: tuple[int, ...] = ()

    @classmethod
    def from_env(cls) -> Settings:
        origins = _split_env("SAFEROUTE_CORS_ORIGINS") or list(_DEV_ORIGINS)
        hours: tuple[int, ...] = ()
        raw_hours = _split_env("SAFEROUTE_PRELOAD_HOURS")
        if raw_hours:
            hours = tuple(sorted({int(h) for h in raw_hours if h.isdigit() and 0 <= int(h) <= 23}))
        return cls(
            cors_origins=origins,
            log_level=os.getenv("SAFEROUTE_LOG_LEVEL", "INFO").upper(),
            preload_hours=hours,
        )


def configure_logging(level: str) -> logging.Logger:
    logging.basicConfig(
        level=getattr(logging, level, logging.INFO),
        format="%(asctime)s %(levelname)-8s %(name)s | %(message)s",
        datefmt="%H:%M:%S",
    )
    return logging.getLogger("saferoute")
