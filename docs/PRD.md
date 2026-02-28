# Safe Route Vancouver — Product Requirements & Design

This is the spec the implementation follows. Source files cite it by section
(`PRD §6.2`, `§12 Q3`), so this document is the place to look when a comment
explains *what* the code does but not *why* it was allowed to.

Where reality contradicted the original plan, the section says so and records
what changed. Those revisions are the most interesting part of the document.

---

## Contents

1. [Goal](#1-goal)
2. [Non-goals](#2-non-goals)
3. [Study area and users](#3-study-area-and-users)
4. [Milestones](#4-milestones)
5. [Data layers](#5-data-layers)
6. [Method](#6-method)
7. [API](#7-api)
8. [Interface](#8-interface)
9. [Validation](#9-validation)
10. [Performance budget](#10-performance-budget)
11. [Data policy](#11-data-policy)
12. [Open questions](#12-open-questions)

---

## 1. Goal

Given two points in Vancouver and a time of day, produce a walking route that
trades a small amount of extra distance for measurably lower exposure to an
estimated risk surface — and show the user exactly what that trade cost.

The output that matters is a single honest sentence: *"18% longer, 41% lower
exposure."* A route the user cannot evaluate is not useful, so every part of the
system is built to keep that comparison visible and interpretable.

Success criteria:

- A continuous control from *shortest* to *safest*, not a binary toggle.
- A risk surface a user can inspect layer by layer and hex by hex.
- Honest disclosure of what the underlying data can and cannot support.
- At least one **measured** claim of predictive skill, not just a plausible map.

## 2. Non-goals

- **Not a safety product.** No guarantees, no emergency use, no advice.
- **No personal data.** Nothing about the user is stored or transmitted.
- **No turn-by-turn navigation.** This compares routes; it doesn't guide walks.
- **No live conditions.** The surface is historical, not real-time.
- **No individual-level prediction.** The unit of analysis is a hex, never a
  person.
- **No cities other than Vancouver.** The data pipeline is deliberately specific
  to what this city publishes.

## 3. Study area and users

The City of Vancouver proper (~115 km²), as defined by OpenStreetMap's boundary
for `City of Vancouver, British Columbia, Canada`. Metro Vancouver municipalities
(Burnaby, Richmond, the North Shore) are out of scope: VPD data stops at the city
line, so anything beyond it would be a confident-looking blank.

The intended reader is someone deciding how to walk home late — and, equally, a
reader evaluating whether the model deserves any trust at all. The interface
serves both: the map answers the first, the layer inspector and the
[About](#8-interface) panel answer the second.

## 4. Milestones

| Milestone | Scope | State |
|---|---|---|
| **M0** | Crime ingestion → `crime_hexes.parquet` | ✅ done |
| **M1** | OSMnx walk graph + Dijkstra routing CLI | ✅ done |
| **M2** | FastAPI + React web app, heatmap, both sliders, stat line | ✅ done |
| **M3** | Collisions, lighting, venues, transit; composite + real time-of-day | ✅ done |

M1 acceptance: at `alpha=0` the router reproduces a plain shortest path by
length; at high `alpha` a known origin/destination pair measurably detours.

## 5. Data layers

Each layer is independently runnable, idempotent, and writes one parquet keyed
by H3 index. Missing layers degrade gracefully rather than crashing — an absent
lighting file means no darkness penalty, not a zeroed-out city.

### 5.1 Violent crime — VPD GeoDASH open data

The intended input: `Offence Against a Person` records from the VPD open-data
archive, as points.

**Revision — the data does not work that way.** Every person-offence record in
the published CSV is redacted: `X = Y = 0`,
`HUNDRED_BLOCK = "OFFSET TO PROTECT PRIVACY"`, `HOUR = 0`. VPD's FAQ confirms
that no time or street location is provided for these offences. The offset points
described in §6.2 exist only in VPD's interactive map, not in anything
downloadable.

Consequence: **violent crime is available at neighbourhood resolution only** (24
areas). The layer is therefore a choropleth — count per neighbourhood, converted
to a rate (§5.5), percentile-ranked, painted flat across each neighbourhood's
hexes. We deliberately do **not** KDE-smooth neighbourhood centroids; that would
fabricate sub-neighbourhood precision the data cannot support, which is exactly
what §6.2 exists to prevent. The UI must disclose this resolution.

Neighbourhood geography is recovered from the **property-crime points in the same
file** — they carry real coordinates *and* the same 24 neighbourhood labels — so
no external boundary file or name reconciliation is needed. Property crime is
used **only** to assign hexes to neighbourhoods, never as a risk input: property
offences say little about risk to a person walking past.

### 5.2 Street lighting — City of Vancouver

Street-lighting pole locations. The naive metric (poles per hex) is biased: a hex
containing more road contains more poles regardless of how well any street is
lit. The layer therefore measures **poles per 100 m of walkable street**, with
street length taken from the M1 walk graph. Hexes with almost no walkable street
get a neutral fill rather than an extreme value computed from a tiny denominator.

Pole influence radius: 25 m (`LIGHTING_BUFFER_M`).

### 5.3 Eyes on the street — OSM venues + TransLink GTFS

Two complementary signals for whether a street is populated:

**Open-late venues.** OSM features carrying `opening_hours`, filtered to those
open past 22:00, KDE-smoothed (raw per-hex counts are too zero-inflated to rank).
A **missing** `opening_hours` tag is *unknown*, never *closed* — absence must not
manufacture danger. OSM coverage is patchy and chain-biased; this is a proxy.

**Transit frequency.** Departures per stop **per hour of day** from the TransLink
GTFS static feed on a representative weekday, KDE-smoothed with stops weighted by
that hour's departures, and percentile-ranked **within each hour** so "high"
always means "high for this time of day". The requirement is frequency at the
queried hour, not mere stop presence: a stop with four buses an hour at 23:00 is
a fundamentally different signal from one with no night service.

**Combination.** At hour *t*, eyes-on-the-street is
`max(open_venue_pct, transit_pct[t])`. The stronger signal wins rather than the
two diluting each other — a street with a frequent night bus is not empty even
when every shop is shut.

### 5.4 Pedestrian collisions — VPD GeoDASH

`Vehicle Collision or Pedestrian Struck` records. Unlike person-offences these
carry **real coordinates and real hours**, so they support the point-KDE of §6.2
and are the only layer that can be backtested (§9).

### 5.5 Population denominator — Census 2016 local areas

Raw counts paint downtown red for being busy. The crime layer is normalized to a
**rate per 1,000 residents** using Census 2016 local-area profiles — the newest
vintage the City publishes at this geography.

Two known limitations, accepted deliberately:

- Residential population misses commuters, visitors, and night-time crowds. For
  the Central Business District this is a large undercount. The effect dwarfs any
  drift from the 2016 vintage, which is why the older-but-correct-geography file
  is preferred over a newer file at the wrong geography.
- **Stanley Park and Musqueam have no census population.** They are masked as
  *no data* (§12 Q3), never scored as safe.

Ranking rates rather than counts moves Strathcona above the CBD to the top of the
distribution and drops high-population Kitsilano roughly 30 percentile points.

### 5.6 Street network — OSMnx

The `network_type="walk"` graph for the study area, cached as GraphML
(57,360 nodes / 171,036 edges). NetworkX handles this comfortably; no routing database is
warranted at city scale.

## 6. Method

### 6.1 Spatial index

H3 resolution 9 (~174 m edge, ~0.105 km² per cell) gives 1,569 cells over
Vancouver's walkable extent — fine enough to be block-ish, coarse enough that the entire surface
ships to the client in a single request. Hexagons avoid the neighbour-distance
artefacts of a square grid.

### 6.2 Positional uncertainty and smoothing

Point layers are smoothed with an isotropic Gaussian KDE at a **fixed** bandwidth,
computed directly rather than via scipy's sample-size rule: the smoothing must
reflect known positional uncertainty in the source, not how many points happen to
exist.

- **Diffuse ambient signals** (venues, transit): 300 m. You can see and reach a
  lit, busy street from a block or two away, so generous smoothing is
  conceptually right.
- **Collisions**: 150 m. These carry real, intersection-anchored coordinates with
  no provider offsetting, and the backtest shows skill rising monotonically as
  bandwidth shrinks (AUC 0.90 @ 100 m → 0.75 @ 900 m). 150 m keeps most of that
  gain while staying at hex scale, rather than tuning to the single best
  held-out value.

The rule this section really encodes: **never smooth a source finer than its true
resolution, and never invent resolution a source doesn't have.** That is why
§5.1's neighbourhood choropleth is not KDE-smoothed.

### 6.3 Normalization

Every layer is **percentile-ranked into [0, 1]** before entering the composite.
Incident densities have heavy right tails; without ranking, one extreme hex
compresses the rest of the city into indistinguishable near-zero values. Ranking
also makes the layers commensurable — a crime percentile and a lighting
percentile mean the same kind of thing, which is what makes a weighted sum
defensible at all.

### 6.4 Time of day

Two factors apply only at night:

```
dark(h,t)  = (1 - lighting_pct)   if night else 0
empty(h,t) = (1 - eyes_pct(t))    if night else 0
```

Night is determined by **real Vancouver sunrise/sunset** for the current date,
not a fixed clock hour. The seasonal swing is too large to fake: December sunset
is before 16:30, June sunset after 21:00. Implemented from the US Naval
Observatory almanac algorithm with no external dependency, plus a DST-aware
Pacific offset.

### 6.5 Composite score

```
danger(h,t) = w_crime·crime_pct
            + w_dark·dark(h,t)
            + w_empty·empty(h,t)
            + w_collision·collision_pct
```

Default weights — `crime 0.40, dark 0.25, empty 0.20, collision 0.15` — are
**documented judgment calls, not fitted values**. There is no ground-truth
"danger" label to fit against, and pretending otherwise would be the single most
misleading thing this project could do. Crime leads because it is the signal most
directly about harm to a person; collisions trail because they describe a
different hazard; darkness and emptiness sit between as well-attested
environmental correlates.

Because the weights are judgment, they are **exposed and editable** in the UI's
dev panel, and both API endpoints accept overrides (normalized to sum to 1). A
reader who disagrees can re-score the city live rather than argue with a
constant.

`composite_danger` is a single pure function used by both the per-hex surface and
the per-edge routing cost, so the map and the route can never disagree.

### 6.6 Routing cost

```
danger(e,t) = length-weighted mean of danger(h,t) over the hexes e traverses
w(e,t)      = length(e) · (1 + alpha · danger(e,t))
```

`alpha ∈ [0, 3]`, user-controlled; `alpha = 0` is a plain shortest path. Default
1.0 — not 0 (the app would have no purpose) but not so high it overstates
confidence in a rough model (§12 Q4).

Edges are annotated **once** with their four raw layer values; the hour-dependent
composite is evaluated per request. This is what makes the time slider
interactive without re-annotating 100k+ edges per hour.

Routing is Dijkstra over a `MultiDiGraph`, taking the minimum cost across
parallel edges.

## 7. API

Two endpoints plus a health probe:

| Endpoint | Purpose |
|---|---|
| `GET /api/health` | Readiness: what is loaded, graph size, cached hours |
| `GET /api/hexes?hour=` | The whole surface for an hour: composite, per-factor contributions, raw layers, neighbourhood metadata |
| `POST /api/route` | Chosen route + `alpha=0` baseline + comparison stats |

Requirements:

- Both accept optional weight overrides, normalized server-side.
- The default surface is cached per hour; override surfaces are not (they are
  unbounded in cardinality).
- NaN is not valid JSON. Unscored values serialize as `null`, and the client must
  render `null` as *no data*, never as zero.
- Endpoints outside the city bbox, or more than 250 m from any walkable street,
  are **rejected with a readable message**. Silently snapping a click in the
  harbour to the nearest shore node would return a confident-looking nonsense
  route — the worst possible failure for a tool asking to be trusted.

## 8. Interface

A dark map with a control panel. Requirements:

- **Click A then B.** Address geocoding is a secondary path, bounded to the city.
- **Two sliders**: detour tolerance (shortest ↔ safest) and hour of day.
- **Both routes drawn** — chosen and shortest-path baseline — with the stat line
  comparing them, including walking time at 4.8 km/h.
- **Layer inspector**: composite plus each input layer, on one sequential
  colour ramp (viridis: perceptually uniform and colourblind-safe) so values are
  comparable across layers. Opacity stays below full so the map never overstates
  certainty.
- **Hex hover** shows the per-factor contribution breakdown. This is the feature
  that makes the score interpretable rather than an oracle.
- **No-data hexes render grey**, distinct from every value on the ramp.
- **Shareable URL state** (`#o=…&d=…&a=…&h=…&l=…`) so any comparison can be sent
  as a link and restored cold.
- **Standing disclosure** on screen, not buried in a menu, plus an About panel
  covering the data's limits and the backtest result.

## 9. Validation

The honest question about any risk map: does it predict the future, or merely
describe the past?

Only the collision layer can answer — it is the sole danger input with both real
coordinates and real dates. Violent crime is redacted to neighbourhood level with
no timestamp, so it cannot be backtested spatially, and this must be stated
plainly rather than left to inference.

Protocol: train the KDE surface on 2003–2020 collisions, test against 2021–2025
collisions it never saw.

| Metric | Result |
|---|---|
| ROC AUC | 0.886 (0.5 = no skill) |
| Top 10% of hexes capture | 49% of held-out collisions |
| Top 20% of hexes capture | 68% |
| Spearman (predicted vs actual) | 0.77 |

A bandwidth sensitivity sweep accompanies it (§6.2).

**What this does and does not license.** It shows the collision layer has real
predictive skill. It says nothing about the crime layer, and nothing about the
composite as a whole. The claim is bounded on purpose.

## 10. Performance budget

- Startup may be slow (graph load + one-time edge annotation, ~7 s locally); a
  request must not be.
- `GET /api/hexes` for a cached hour: served from memory.
- `POST /api/route`: two Dijkstra runs (chosen + baseline) with no re-annotation.
- The whole surface (1,569 hexes) fits in one response, so the client never
  paginates or tiles.

## 11. Data policy

- **Raw and processed data are gitignored and never committed.** The repository
  carries code and the pipeline that reproduces the data, not the data itself.
  Sources are separately licensed, and several prohibit redistribution.
- Every ingester is independently runnable and idempotent.
- The one exception is a small packaged census extract, kept because the source
  CSV sits behind a Cloudflare interstitial that cannot be scripted; its
  provenance is documented in the module.
- Attribution for every source appears in the README and the LICENSE.

## 12. Open questions

Recorded during design; each is answered by the implementation.

**Q1 — Does the lighting dataset distinguish luminaire types?**
Answered: not usefully. The ingester prints any lamp/fixture descriptor it finds
so the question stays checkable against future data drops, but the current
schema does not support weighting by lamp type. Poles per 100 m of street is what
the data supports.

**Q2 — Can VPD's crime archive be fetched without browser automation?**
Answered: yes. The "All Years / All Neighbourhoods" archive is served as a static
zip, so a plain GET is scriptable and idempotent. (The interactive form posts
through a script that currently 404s, and a direct POST returns 405 — the static
archive is the reliable path.)

**Q3 — What happens to hexes with no census population?**
Answered: they are masked as *no data*, never scored as safe. Stanley Park and
Musqueam have no residential population, so a per-capita rate is undefined there.
Treating undefined as zero would paint the two areas as the safest in the city —
a park at 2 a.m. rendered maximally safe would be an indefensible failure. Those
hexes score from the remaining factors with the weights renormalized, report the
crime contribution as `null`, and render grey.

**Q4 — What should the default detour tolerance be?**
Answered: `alpha = 1.0`. Zero leaves the product pointless on first load; 3.0
implies more confidence in the surface than it has earned. 1.0 produces a visible
detour on most routes while keeping the extra distance modest, and the slider
makes the choice the user's.
