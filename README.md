# Safe Route Vancouver

Walking routes through Vancouver that trade a little extra distance for lower
estimated risk exposure, plus an interpretable hex heatmap of the risk surface.
A single slider — *Shortest ←→ Safest* — continuously trades path length against
accumulated risk.

![Kerrisdale to Strathcona at 2am: the chosen route (orange) detours around the
highest-exposure hexes for 1% extra distance and 11% lower exposure vs the
shortest path (grey)](docs/hero.jpg)

*Kerrisdale → Strathcona at 02:00 — the chosen route (orange) trades **+1.2%
distance for −10.8% exposure** against the shortest path (grey), over the
night-time composite risk surface.*

**Personal / portfolio project. Not a safety product.** See
[Required disclosures](#required-disclosures).

---

## Status

| Milestone | Scope | State |
|---|---|---|
| **M0** | Crime ingestion → `crime_hexes.parquet` | ✅ done |
| **M1** | OSMnx walk graph + Dijkstra routing CLI | ✅ done |
| **M2** | FastAPI + React web app, heatmap, both sliders, stat line | ✅ done |
| **M3** | Collisions, lighting, venues; composite + real time-of-day | ✅ done¹ |

¹ M3 layers built: pedestrian collisions (point-KDE, §6.2), street lighting,
open-late venues, TransLink transit frequency by hour (§5.3), and census
per-capita normalization with no-data masking (§5.5, §12 Q3); composite scoring
(§6.5) with sunrise/sunset-driven time-of-day (§6.4). **No open data gaps** —
every PRD data layer is implemented.

---

## Important: what the VPD data actually provides

The PRD assumed violent-crime records come as **offset points** that can be
KDE-smoothed to 174 m hexes (§6.2). The real open-data CSV does not work that way,
and this shapes the whole crime layer:

- Every `Offence Against a Person` record is **redacted** in the open data:
  `X = Y = 0`, `HUNDRED_BLOCK = "OFFSET TO PROTECT PRIVACY"`, `HOUR = 0`.
- VPD's FAQ confirms it: *"No time or street location name will be provided for
  these offences."* The offset points the PRD describes exist only in VPD's
  interactive **map**, not the downloadable data.
- So **violent crime is available at neighbourhood resolution only** (24 areas).

**Consequence.** The crime layer is a **neighbourhood choropleth**: violent
count per neighbourhood, percentile-ranked, painted flat across the hexes each
neighbourhood covers. We deliberately do **not** KDE-smooth neighbourhood
centroids — that would fabricate sub-neighbourhood precision the data cannot
support, which is exactly what PRD §6.2 set out to avoid. The UI must disclose
that violent-crime resolution is the neighbourhood, not the block.

Neighbourhood geography is learned from the **property-crime points in the same
file** (they carry real coordinates *and* the same 24 VPD neighbourhood labels),
so no external boundary file or name reconciliation is needed. Property crime is
used **only** to place hexes into neighbourhoods — never in the risk score (PRD).

Collisions (`Vehicle Collision or Pedestrian Struck`) *do* carry real points and
hours, so the point-KDE of §6.2 and time-of-day of §6.4 remain viable — for that
layer, in M3.

---

## Setup

Python 3.11+, managed with [`uv`](https://docs.astral.sh/uv/).

```bash
uv sync
```

## Run the pipeline

```bash
# M0 — download VPD crime data and build the neighbourhood choropleth layer.
uv run python -m ingest.crime --download --render
#   -> data/processed/crime_hexes.parquet  (+ .png sanity render)

# M1 — build & cache the Vancouver walking graph (downloads from OpenStreetMap).
uv run python -m ingest.network

# M3 — additional layers (collisions need no download; lighting/venues fetch data)
uv run python -m ingest.collisions          # from the VPD file already downloaded
uv run python -m ingest.lighting --download # City of Vancouver street-lighting-poles
uv run python -m ingest.venues              # OSM open-late POIs via Overpass
uv run python -m ingest.census              # population denominator (packaged extract;
                                            # source CSV is Cloudflare-gated, see module docstring)
uv run python -m ingest.transit --download  # TransLink GTFS -> stop frequency per hour

# M1 — route between two points. alpha=0 is the shortest path; higher detours.
uv run python -m core.route_cli \
    --origin 49.2627 -123.1207 \
    --dest   49.2695 -123.0700 \
    --alpha 2.0
```

Each `ingest/*.py` is independently runnable and idempotent. **Raw and processed
data are gitignored and never committed.**

## Run the web app (M2)

```bash
# 1. API (loads the graph + crime surface once, ~7 s at startup)
uv run uvicorn api.main:app --port 8000

# 2. Frontend (Vite proxies /api -> :8000)
cd web && npm install && npm run dev      # http://localhost:5173
```

Click the map to set **A** then **B**; drag *Shortest ←→ Safest* to trade
distance for exposure; drag the time slider; hover any hex for its factor
breakdown. Both the chosen route and the shortest-path baseline are drawn, with
a stat line comparing them (including walking time at 4.8 km/h). Endpoints:
`GET /api/hexes?hour=` and `POST /api/route`.

Route state is mirrored into the URL hash
(`#o=lat,lng&d=lat,lng&a=1.5&h=21&l=crime`), so any comparison can be shared as
a link — opening it cold restores the points, sliders, and layer.

## Test

```bash
uv run pytest            # M1 acceptance; skips if artifacts are missing
```

---

## Risk model

```
danger(h,t) = w_crime*crime_pct + w_dark*dark(h,t) + w_empty*empty(h,t) + w_collision*collision_pct
dark(h,t)   = (1 - lighting_pct)   if night else 0
empty(h,t)  = (1 - open_venue_pct) if night else 0
```

Night is defined by real Vancouver sunrise/sunset ([`core/solar.py`](core/solar.py)),
so routes and the heatmap genuinely differ between 14:00 and 02:00. Each layer is
percentile-ranked (§6.3). Layer construction:

- **crime** — neighbourhood choropleth (see above), normalized to a **rate per
  1,000 residents** (2016 census local-area profiles — newest the City publishes;
  the §5.5 caveat that residential population misses commuters dwarfs the
  vintage drift). Ranking rates instead of raw counts moves Strathcona above
  the CBD at #1 and drops high-population Kitsilano ~30 percentile points.
  **Stanley Park and Musqueam have no census population and are masked as
  "no data"** — rendered grey, crime factor excluded with weights renormalized,
  never scored as "safe" (§12 Q3).
- **collisions** — Gaussian-KDE from points, fixed 300 m bandwidth (§6.2).
- **lighting** — **poles per 100 m of walkable street** (§5.2), street length
  measured from the walk graph so the metric isn't biased by hexes that simply
  contain more road; street-sparse hexes get a neutral fill.
- **venues** — open-late (past 22:00) OSM points, KDE-smoothed (not raw hex
  counts, which are too zero-inflated to rank meaningfully).
- **transit** — TransLink GTFS departures per stop **per hour of day** on a
  representative weekday, KDE-smoothed with stops weighted by that hour's
  departures, percentile-ranked within each hour (§5.3: frequency at the
  queried hour, not stop presence). "Eyes on the street" at hour *t* is
  `max(open_venue_pct, transit_pct[t])` — a street with a frequent night bus
  is not empty even with every venue closed, so the stronger signal wins.

Edge cost: `w(e) = length(e) * (1 + alpha * mean_danger_over_hexes(e))`. Edges are
annotated once with the four raw layer values; hour-dependent danger is computed
per request, so no per-hour re-annotation. Weights and tunables live in
[`core/config.py`](core/config.py) and can be tuned live in the UI's **⚙ Weights**
dev panel (§6.5) — both endpoints accept optional weight overrides
(`/api/hexes?w_crime=…`, or `weights` in the `/api/route` body), normalized to
sum to 1.

---

## Validation

Does the risk surface predict the future, or just describe the past? We can test
this on the **collision layer** — the one danger input with real coordinates
*and* years (violent crime is redacted to neighbourhood level with no timestamp,
so it can't be backtested spatially).

```bash
uv run python -m analysis.backtest_collisions   # -> data/processed/backtest_collisions.png
```

Train the KDE surface on **2003–2020** collisions, then test against **2021–2025**
collisions it never saw:

| Metric | Result |
|---|---|
| ROC AUC | **0.886** (0.5 = no skill) |
| Top 10% of hexes capture | **49%** of held-out collisions |
| Top 20% of hexes capture | **68%** |
| Spearman (predicted vs actual) | 0.77 |

So the surface has real, measured predictive skill — not just a description of
where incidents happened to land historically.

**Bandwidth sensitivity** (`analysis/bandwidth_sensitivity.py`): skill rises
monotonically as the KDE bandwidth shrinks (AUC 0.90 @ 100 m → 0.75 @ 900 m),
because collisions are intersection-anchored with real coordinates — the §6.2
offset-uncertainty rationale for 300 m doesn't apply to them. The collision
layer therefore uses **150 m** (hex-scale; keeps most of the gain without
tuning to the single best held-out value). Venues/transit keep 300 m — ambient
"eyes on the street" is genuinely diffuse.

## Required disclosures

The app estimates **reported incident density, not risk**. Reporting rates vary
by area and offence type. Violent-crime locations are provided only at the
neighbourhood level and the category is a broad aggregate that includes domestic
incidents (not meaningfully predictive of risk to someone walking past). This is
not a safety guarantee and should not override your own judgment.

## Data sources

- VPD GeoDASH open data — <https://geodash.vpd.ca/opendata/> (public domain / CC0)
- OpenStreetMap via OSMnx — walking network and open-late venues
- City of Vancouver Open Data — street lighting poles; census local area profiles
  (© Statistics Canada, Census 2016, custom order for CoV Local Areas)
- Route and schedule data © TransLink — GTFS static feed
  (<https://gtfs-static.translink.ca/gtfs/google_transit.zip>), non-commercial use
