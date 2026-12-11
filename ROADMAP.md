# Roadmap

Feature ideas and planned work for OceanECO. Shipped items move to [CHANGELOG.md](CHANGELOG.md);
detailed designs live in [notes/](notes/).

## Next (v1.1 candidates)

### v2 deploy: SalishSeaCast bottom-layer backfill
v2's API reads SSC's bottom only from stored `depth = -1` rows, so at the v2 cutover:
1. Update the PROCESS machine's code first, so new ingests write the -1 rows and the image
   step renders `bottom.webp` (both ride along with sync).
2. On the API machine, backfill every year already there:
   `docker compose -f docker-compose.prod.api.yml --env-file .env.prod.api exec api python -m shared.ssc_schema`
   (hourly a day at a time, daily a month at a time; rerunnable, `--start` resumes; dev took
   ~20 s per hourly day and ~15 s per daily month, ~1 h for 2007 onward). Until it finishes, "bottom" has no data for the dates it hasn't reached.
3. Historic hourly `bottom.webp` tiles aren't regenerated: `/png` renders them on demand from the rows.

### LiveOcean in v2
Served end to end: pipeline (`process/LO/`), every model endpoint, and the frontend's Model menu
across all panes. Scheduled by `lo-scheduler` (`LO/flows.py`). Still to do: the production backfill and sync, and filling the other nine variables (locally only temperature
spans the archive).

### Polygon / region queries
Draw an area (not just a Cross-Section line) and get area-averaged timeseries plus exposure stats,
e.g. % of area with Ω aragonite < 1 or DO below hypoxic thresholds. Shellfish tenures, MPAs and
inlets are areas, so this is the most management-relevant gap.
- Decided 2026-12-11: the circle stays the default, then named areas, then freehand polygons for
  specific needs. Named inlets and sounds shipped (`config/areaPresets.ts`). The API already takes
  any `polygon` inside the circle, so what's left is the frontend:
  - MPAs from the reference layers (`protected_areas.geojson`) as named areas, simplified first.
    Aquaculture sites are points, so they can't be areas.
  - Freehand polygons: draw with mapbox-gl-draw (`useMapDrawTools.ts`), send the ring and the
    circle enclosing it, and put the vertices in share links (named areas go by id).
  - Exposure stats (% of the area below a threshold) still need the model per cell, not its mean.
- Reuse: mapbox-gl-draw wiring from Cross-Section (`useMapDrawTools.ts`), `shared/grid_lookup.py` for cell selection.

### Area tab: more views
The observation box (`area/AreaPanel.vue`, `/obsArea`) has Points and Mean. Next: a monthly
climatology across years, a time × depth heatmap for wide depth ranges (`TimeDepthHeatmap`),
and the model at the circle's centre over the same depth range as an overlay.

### Area tab: make the Mean scientifically defensible
Points (each source kept distinct) is fine; the Mean mixes platforms and can be challenged on:
- **Units/correctness first:** 12 ERDDAP DO sensors are stored unconverted, so the Mean can average
  mixed units; confirm all DO is µmol/kg before combining.
- **Non-comparable methods:** extracted bottle chl vs in-situ fluorometer chl (factor 2–5 apart) are
  both `chlorophyll`; split them into separate variables. Same rule for future pH (scale/method).
- **Composition artifacts:** the mean jumps when a mooring starts/ends or a cruise passes. Show per-bin
  contributors (n, source types) and between-platform spread, and label it a "composite of available
  observations".
- **Anomaly mode:** subtract each platform's own climatology before combining. This is the standard
  merge method, and it removes offset, depth and composition bias.
- Depth/season bias inside the box: casts are sample-weighted, not depth-weighted, and cruise-seasonal.
  Depth stratification is covered by the time × depth heatmap above.

### Threshold alerts + "current conditions" panel
Surface where sensors or model regions are corrosive/hypoxic *now* (latest data or forecast), with
optional per-site email/RSS subscriptions.
- Reuse: Extreme Events (incl. compound conditions) logic in `analysis/AnalysisPanel.vue`.

### Map animation export (MP4/GIF)
Render the time animation of a variable over a window as a clip, for outreach and case studies.
- Reuse: existing time-animation loop in `TimeControls.vue` and value-packed tiles.

### Model-skill scorecard
Bias / RMSE / correlation for every in-domain sensor × variable, as a table and as colour on the
buoys, so users can see where to trust the model.
- Reuse: Sensor–Model comparison stats in `comparison/ComparisonPanel.vue`.

### Mobile / tablet layout
Replace `MobileBlocker.vue` with a reduced layout (map + one variable + point click + timeseries)
for field users. Share links already carry the view.

## Later / ideas

- **IOS ship casts on a schedule** — `ios_casts_to_ch.py` is CLI-only; a weekly Prefect flow running `--since <last year>` would pick up new casts. The first full-archive load (~124k casts) has to run by hand.
- **Argo on a schedule** — `argo_to_ch.py` is CLI-only; a weekly flow running `--since <last year>` would pick up new profiles and their delayed-mode revisions. The first full load (~2 h) has to run by hand.
- **Per-deployment colours in a merged sensor's series** — a merge plots as one line today; colouring by member (the data is in `members`) would show where one deployment ends and the next begins.
- **DFO MEDS buoys** — `catalog_dfo_meds.yml` is imported but every entry is `inactive`, so `/sensors` hides them; mark them `archive: true` instead to show their history without hourly polling.
- **Shellfish harvest closures layer** — DFO Pacific's active prohibition orders, from the CSSP service (`egisp.dfo-mpo.gc.ca/arcgis/rest/services/CSSP/Data_Public/MapServer/3`, query by attribute `DFO_REGION=4` and clip to the map domain, since its spatial filter fails server-side; ~530 orders, ~1.2 MB). A dev prototype (removed before 2.0) showed two problems to solve first:
  - **One red overstates it.** About 150 biotoxin orders close all bivalves across whole subareas, but about 55 leave oysters, mussels and littleneck/Manila clams open, so the Strait of Georgia looks closed for everything. Shade by what is closed, for example solid for all bivalves and a hatch for some species.
  - **It must never be stale.** Closures change daily: it needs a daily flow serving the file, and the frontend should hide data more than about 24 h old and point to DFO's notices ("not for harvest decisions").
- **Multiple points in Explore** — compare several map points at once, as Area compares circles. A "Pin point" prototype that overlaid each pin's model line on the Timeseries was tried and reverted on 2026-12-11. Open questions: how adding a point differs from moving the clicked one, what Model depth / Sensor depth show with several points (stacked sections?), how a selected sensor and climatology relate to each point, and how pins out of the model domain are explained.
- **Reference layers on a schedule** — protected areas and aquaculture sites are refreshed by hand with `fetch_map_layers.py`; a monthly run would keep them current. Washington aquaculture leases are not included yet.

## Parked

- **Bathymetry raster layer** — kept but unused; needs UX for "map shows bathymetry, charts show another variable".
- **Mapbox buoy clustering** — planned once sensor density makes nearest-station click selection ambiguous.
