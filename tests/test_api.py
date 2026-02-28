"""API contract tests against the synthetic city — no data artifacts needed.

``api.main`` loads the real graph and the real parquet layers in its lifespan
handler, which a fresh clone doesn't have. Rather than skip (which would leave
the whole HTTP surface untested on every commit), these tests start the app
with the lifespan's two expensive inputs — ``build_walk_graph`` and
``scoring.load_layers`` — swapped for the synthetic fixtures.

Everything below the swap is the real code: real routing, real scoring, real
serialization, real validation.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from core import config
from tests.conftest import SPAN_M, _latlng


@pytest.fixture(scope="module")
def client(synthetic_graph, synthetic_layers, tmp_path_factory):
    from api import main

    # The lifespan refuses to start without the crime parquet; point the check
    # at a real (empty) file so the guard passes and the fixtures do the work.
    marker = tmp_path_factory.mktemp("data") / "crime_hexes.parquet"
    marker.touch()

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(config, "CRIME_HEXES_PARQUET", marker)
        mp.setattr(main.config, "CRIME_HEXES_PARQUET", marker)
        mp.setattr(main, "build_walk_graph", lambda *a, **k: synthetic_graph.copy())
        mp.setattr(main.scoring, "load_layers", lambda *a, **k: synthetic_layers)
        main._HEX_CACHE.clear()
        with TestClient(main.app) as c:
            yield c
        main._HEX_CACHE.clear()


def _mid_points():
    mid = SPAN_M / 2
    return _latlng(STEP_IN := 300.0, mid), _latlng(SPAN_M - STEP_IN, mid)


# --- health ----------------------------------------------------------------


def test_health_reports_what_is_loaded(client):
    body = client.get("/api/health").json()
    assert body["status"] == "ok"
    assert body["hexes"] > 0
    assert body["graph_nodes"] > 0
    assert body["graph_edges"] > 0
    assert body["version"]


# --- /api/hexes ------------------------------------------------------------


def test_hexes_payload_shape(client):
    body = client.get("/api/hexes?hour=2").json()
    assert body["hour"] == 2
    assert set(body["weights"]) == {"crime", "dark", "empty", "collision"}
    assert body["weights"]["crime"] == pytest.approx(config.WEIGHTS.crime)
    assert body["hexes"]

    hexes = body["hexes"]
    assert all(0.0 <= h["danger"] <= 1.0 for h in hexes)
    sample = hexes[0]
    assert set(sample["factors"]) == {"crime", "dark", "empty", "collision"}
    assert {"crime_pct", "collision_pct", "lighting_pct", "transit_pct", "eyes_pct"} <= set(
        sample["raw"]
    )


def test_hexes_night_is_more_dangerous_than_day(client):
    """Darkness/emptiness switch on after sunset, so the surface must shift."""
    day = {h["h3"]: h["danger"] for h in client.get("/api/hexes?hour=14").json()["hexes"]}
    night = {h["h3"]: h["danger"] for h in client.get("/api/hexes?hour=2").json()["hexes"]}
    assert day.keys() == night.keys()
    assert all(night[k] >= day[k] - 1e-9 for k in day)
    assert any(night[k] > day[k] + 1e-6 for k in day)


def test_unscored_hexes_serialize_as_null_not_zero(client):
    """NaN crime must reach the client as JSON null — "no data", never "safe"."""
    hexes = client.get("/api/hexes?hour=2").json()["hexes"]
    unscored = [h for h in hexes if not h["crime_scored"]]
    assert unscored, "fixture should contain a no-census-population corner"
    for h in unscored:
        assert h["factors"]["crime"] is None
        assert h["raw"]["crime_pct"] is None
        assert h["crime_rate_per_1k"] is None
        assert h["danger"] > 0  # scored from the remaining factors


def test_static_mount_does_not_shadow_the_api(client):
    """Single-service mode mounts the frontend at "/". The catch-all mount must
    come after the API routes, or every /api call would 404 into the SPA."""
    from api import main

    if not main.WEB_DIST.is_dir():
        pytest.skip("no built frontend — run `npm run build` in web/")
    assert client.get("/api/health").status_code == 200
    assert client.get("/api/hexes?hour=2").status_code == 200
    index = client.get("/")
    assert index.status_code == 200
    assert '<div id="root">' in index.text


def test_hexes_response_is_compressed(client):
    """The surface is large and refetched on every hour change, so it must not
    go out uncompressed."""
    r = client.get("/api/hexes?hour=2", headers={"Accept-Encoding": "gzip"})
    assert r.status_code == 200
    assert r.headers.get("content-encoding") == "gzip"


def test_hexes_rejects_out_of_range_hour(client):
    assert client.get("/api/hexes?hour=24").status_code == 422
    assert client.get("/api/hexes?hour=-1").status_code == 422


def test_weight_overrides_change_the_surface_and_are_normalized(client):
    default = client.get("/api/hexes?hour=2").json()
    override = client.get("/api/hexes?hour=2&w_crime=1&w_dark=0&w_empty=0&w_collision=0").json()

    assert override["weights"]["crime"] == pytest.approx(1.0)
    assert sum(override["weights"].values()) == pytest.approx(1.0)

    a = {h["h3"]: h["danger"] for h in default["hexes"]}
    b = {h["h3"]: h["danger"] for h in override["hexes"]}
    assert any(abs(a[k] - b[k]) > 1e-6 for k in a)


def test_default_surface_is_cached_but_overrides_are_not(client):
    from api import main

    main._HEX_CACHE.clear()
    client.get("/api/hexes?hour=7")
    assert 7 in main._HEX_CACHE

    main._HEX_CACHE.clear()
    client.get("/api/hexes?hour=7&w_crime=0.9")
    assert 7 not in main._HEX_CACHE


# --- /api/route ------------------------------------------------------------


def test_route_returns_chosen_baseline_and_stats(client):
    origin, dest = _mid_points()
    r = client.post(
        "/api/route",
        json={"origin": list(origin), "destination": list(dest), "alpha": 3.0, "hour": 2},
    )
    assert r.status_code == 200
    body = r.json()

    assert body["route"]["type"] == "LineString"
    assert body["baseline"]["type"] == "LineString"
    assert body["hour"] == 2
    assert body["is_night"] is True

    stats = body["stats"]
    assert stats["length_m"] >= stats["baseline_length_m"]
    assert stats["mean_danger"] <= stats["baseline_mean_danger"]
    assert stats["danger_delta_pct"] <= 0


def test_route_alpha_zero_matches_its_own_baseline(client):
    origin, dest = _mid_points()
    body = client.post(
        "/api/route",
        json={"origin": list(origin), "destination": list(dest), "alpha": 0.0, "hour": 2},
    ).json()
    assert body["stats"]["length_m"] == pytest.approx(body["stats"]["baseline_length_m"])
    assert body["stats"]["length_delta_pct"] == 0.0


def test_route_rejects_points_outside_vancouver(client):
    origin, _ = _mid_points()
    r = client.post(
        "/api/route",
        json={"origin": list(origin), "destination": [43.65, -79.38], "alpha": 1.0},  # Toronto
    )
    assert r.status_code == 422
    assert "outside Vancouver" in r.json()["detail"]


def test_route_rejects_points_far_from_any_street(client):
    """A click in the water snaps hundreds of metres away — reject it rather
    than silently returning a confident-looking nonsense route."""
    origin, _ = _mid_points()
    water = _latlng(SPAN_M / 2, SPAN_M + 4000.0)  # still inside the city bbox
    r = client.post(
        "/api/route",
        json={"origin": list(origin), "destination": list(water), "alpha": 1.0},
    )
    assert r.status_code == 422
    assert "walkable street" in r.json()["detail"]


@pytest.mark.parametrize("alpha", [-0.5, 3.5])
def test_route_rejects_out_of_range_alpha(client, alpha):
    origin, dest = _mid_points()
    r = client.post(
        "/api/route",
        json={"origin": list(origin), "destination": list(dest), "alpha": alpha},
    )
    assert r.status_code == 422


def test_route_accepts_weight_overrides(client):
    origin, dest = _mid_points()
    r = client.post(
        "/api/route",
        json={
            "origin": list(origin),
            "destination": list(dest),
            "alpha": 2.0,
            "hour": 2,
            "weights": {"crime": 1.0, "dark": 0.0, "empty": 0.0, "collision": 0.0},
        },
    )
    assert r.status_code == 200
    assert r.json()["stats"]["mean_danger"] <= r.json()["stats"]["baseline_mean_danger"]
