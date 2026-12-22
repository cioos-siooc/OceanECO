# Changelog

All notable changes to OceanECO are documented here.
The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

Releases are git tags (`vX.Y.Z`). Before v1.2.5 they were long-lived branches, converted
to tags on 2026-11-27; the dates below for those are the last commit on each branch.

## [Unreleased]

### Added
- **Rivers and lakes on the map**: the basemap's land now has the rivers, and the lakes of 10 ha and up, of BC and Washington cut out, so the Fraser shows as water with the model's values in it, and river casts no longer look like they are on land. New Mapbox style; `scripts/basemap_land.py` builds its two land tilesets from OSM, the BC Freshwater Atlas and USGS NHD, credited on the About page.
- **Compare ship casts**: Shift-click casts on the map, in a stacked-casts spiderfy or in the Casts list to draw them together in the profile drawer, each in its own colour (ringed in it on the map), up to five; chips name each by date and remove it, Clear keeps the latest. The model's profile is drawn for the latest cast, and the CSV menu has one file per cast.
- **One variable for the whole app**: the right-hand variable boxes now list every variable the dashboard has, from the models, sensors, gliders, Argo floats and ship casts (silicate, phosphate and chlorophyll included). A box picks the variable for the map and every chart; those the selected model lacks are tagged "No model". With one picked, the map shows no field (a note replaces the colour bar, and its colour buttons are disabled; each heatmap now has its own Colour settings button next to Auto colour, editing the same range and palette as the map's; chlorophyll, silicate and phosphate have default palettes and ranges), the model-only tabs say so (the Cross-section tab is disabled), Explore and Analysis plot the selected sensor's, glider's or Argo float's readings alone, and the Area tab plots its observations. Sensor cards list these variables too (Folger Pinnacle's chlorophyll was missing). Gliders, Argo floats and ship casts that didn't measure the selected variable now fade on the map, as stations already did. A blank Explore chart now says why (no model value, the sensor doesn't measure the variable, or has none in this range) and, for a sensor, names that variable's record and offers to jump to its last readings or a coarser bin; `/sensorTimeseries` returns that `span` with an empty window. The Area tab's own variable dropdown is gone. The left panel's lists follow it too: rows for stations, gliders, Argo floats and casts that didn't measure it fade and drop below the rest (each part keeps the chosen sort), and the list's filter button is gone, with its Variable and Organization filters and the Merge deployments tolerance (merging stays on at 500 m / ±5 m).
- **Protected areas as named areas**: the Area tab's Named area menu, now searchable, lists the map's 187 marine protected and conserved areas below the inlets and sounds, outlines (holes and parts included) loaded from the reference layer on first open. `/obsArea` and `/modelArea` take `polygon` as MultiPolygon coordinates as well as a ring (up to 5,000 vertices); `fetch_map_layers.py` repairs the layer's outlines to valid geometry, which ClickHouse's `pointInPolygon` requires.
- **LiveOcean raw-run archive**: `LO_ARCHIVE_SAVE=1` downloads each run missing from `LO_ARCHIVE_DIR` whole into it (`fYYYY.MM.DD/layers.nc`, as on the UW share) before the pipeline reads it, so the mirror keeps every raw run; skipped while the mirror is empty. Dev's archive mount is now read-write.
- **Profile depth zoom**: the right drawer's model, glider, Argo and cast profiles have a narrow slider on the depth axis; the value axis refits to the depths shown.
- **Backup restore and table export**: `scripts/restore_backup.sh` loads tables from a `scripts/backup.sh` copy into a db-ch (e.g. staging on the backup host), on later runs reloading only partitions whose parts changed; `BACKUP_TABLES=a,b` makes `backup.sh` send only those tables and no tiles (dev → staging export), leaving other tables' files in the destination alone.
- **Admin dashboard** at `/admin`, behind Cloudflare Access: sensor freshness and controls (on map, auto-harvest,
  harvest now, notes, add sensor, delete data), model run status, Prefect jobs, storage, an audit log with undo, and
  app controls (a notice banner and switches for gliders, Argo floats, casts, the Area tab and a maintenance mode that pauses CSV
  downloads). Read-only until unlocked; API under `/manage` (`api/modules/admin.py`), public switches at `GET /settings`
  Covers both models (LiveOcean's tables and which forecast run holds each day) and every scheduled job (sensors,
  gliders, ONC casts, SSC, LiveOcean, backup); LiveOcean, Argo and grid tables can't be dropped from Storage.
  Gliders, Argo floats and Ship casts sections list every deployment, float and cast mission, and can hide one from
  visitors (map, sensor list, Area tab; `admin_hidden`), with audit and undo
- **Area tab named areas**: beside a drawn circle, a "Named area" menu picks one of ten inlets and sounds (Baynes,
  Desolation and Howe sounds, Saanich, Sechelt, Jervis, Okeover & Malaspina and Burrard inlets, Hood Canal, Strait of
  Georgia). Observations and the model mean are taken inside its outline, not its circle (`polygon` on `/obsArea` and
  `/modelArea`). The map fits to it and draws its outline, in 3D too. Share links carry it by name
- **Area tab model over the whole circle**: the Model toggle now plots the selected model's daily mean over the circle
  and depth range (layers weighted by thickness) across its whole record, with a day-of-year climatology band for
  SalishSeaCast, even with no observations in the circle (`POST /modelArea`, `api/modules/model_area.py`; wide circles
  sample every Nth grid row and column, ~300 cells, so 200 km reads in under a second). The model at each observation
  moves from diamonds into the point tooltips and the CSV. One "Model" legend entry toggles the line and its climatology,
  and the observations are sensor blue, told apart by their map marker shapes
- **Gliders, Argo and Casts tab filters**: each tab's filter button now offers Organization (provider, cast source)
  and Variable filters, and the map's tracks and cast markers follow them
- **ONC Community Fishers casts**: ~13k CTD casts from ONC's Cast Data Map (temperature, salinity, oxygen,
  chlorophyll; 1 m downcast bins) join the DFO IOS casts on the map, in the Casts list, cast profiles and the Area
  tab (`sensors/onc_casts_to_ch.py`, daily on the Prefect deployment `OceanECO-ONC-casts`; backfill with `--all`)
- **UW APL Seaglider and OOI Endurance gliders**: Washington-shelf deployments from the IOOS Glider DAC
  (`sensors/gdac_to_ch.py`) join C-PROOF's on the map, in Explore and in the Area tab, labelled by provider; gliders
  now re-harvest every 3 h on the Prefect deployment `OceanECO-gliders` (C-PROOF was CLI-only). Needs
  `manage_sensors.py setup` once (adds `glider_deployments.provider`)
- **Find a farm or protected area**: a search in the map toolbar's Context row matches names, species and
  designations; a pick turns its layer on and zooms to it, and a farm becomes the clicked point
- **Shellfish and finfish farms toggle separately**: the aquaculture layer splits in two, with distinct icons
  (ochre scallop, salmon fish); the map toolbar's long Layers row becomes Data, Context (protected areas and
  farms) and Basemap rows
- **Model profile download**: the vertical-profile drawer gets a CSV button: one file per drawn profile (clicked
  point, profiler sensor column, cross-section pins) and an "All profiles" long file when several are drawn
- **Area chart hover shows the platform on the map**: hovering a dot in the Points or Depth view rings its
  sensor or cast on the map; a glider or Argo float shows all of its fixes in the box
- **Compare profiles along a cross-section**: as on the glider section, a cursor line with a + in a strip
  above the plot adds that column's model profile to the drawer beside the clicked point's (up to 5, each
  in its colour, drawn as a line on the section and a dot on the map); − removes it, Shift-click adds too, a plain click starts over
- **Auto colour on heatmaps**: Explore's depth view, Cross-Section, the Comparison sections and the glider/Argo
  section get an Auto colour button that fits the shared colour range (map included) to the 2nd–98th
  percentile of the cells in view, depth zoom and glider window respected
- **Auto colour in Area's Depth view**: fits the points in the time zoom; on the map's variable the map follows,
  otherwise the fit stays in the Area charts
- **Glider and Argo comparison**: the Comparison pane now opens for a selected glider or Argo float,
  stacking the model's section, the observed section and model − observation on one shared zoom
  (track and depth; the difference on a blue-white-red scale), with the bias by depth (±1 SD) and bias, r, RMSE and n over the zoomed window
  beside them, and a CSV of the matched cells. Picking another glider while comparing stays on
  Comparison. `/gliderSection` takes an optional `source` and returns `model` on the section's grid.

### Changed
- **Clicked-point marker**: larger, with a stronger dark outline and a white pulse, so it stands out among the map's icons; a static outer ring when the system asks for reduced motion.
- **Variable boxes follow a selected glider, Argo float or ship cast**: they show its own values beside the model's at its place, depth and time (its last profile, the one pinned, or the section cell under the cursor), and the clicked-point marker is hidden until the selection is cleared. `/pointSnapshot` takes `gliderId` + `profiles`, or `castId`, and `depthSpan`.
- **Explore with no data at the clicked point**: clicking outside the model domain with no sensor selected now says "There is no model or observed data at the selected coordinate" in the middle of the chart (line and depth-section views) instead of a blue banner that only suggested picking a point in the model domain. The banner remains for a sensor outside the domain.
- **Area circles edit in place**: drag a circle's centre dot on the map to move it, or its edge to resize it. Its context-bar controls are inline and labelled (Centre, typed in a popover; Radius; the shared Depth range; Named area; a trash icon to remove); the Redraw button and the depth inputs in the toolbar are gone.
- **Admin observation filters** name what they count ("On map 2,000 missions"): a cast row is a mission, not a cast.
- **Harvesters fetch only new data by default**: `ios_casts_to_ch.py` and `argo_to_ch.py` with no flags start a year before the latest stored cast or profile (the whole archive when the table is empty; `--all` for a full run), and `cproof_to_ch.py`/`gdac_to_ch.py` no longer require `--all`.
- **Footer view tabs** move from a strip above the panes to an icon-and-label rail at the footer's left edge, so they
  stand apart from each pane's own controls
- **Left panel date filter**: the observation period moved above the Stations/Gliders/Argo/Casts tabs, labelled
  "Dates", since it applies to every kind, not just the open tab
- **Area tab bin control**: the Auto bin is gone; bins are chosen (1H, 1D, 1W, 1M, 1Y), daily by default
- **Area tab info button**: an ⓘ popover beside the view and time-step controls explains Points, Mean, Depth and 1H–1Y in a line each
- **Area tab Depth view casts**: casts are averaged per kind (CTD, bottle), time bin and depth band, all of them
  instead of the latest 5,000, so a 200 km area returns ~3,000 points rather than ~140,000
- **View tabs moved to the footer**: Explore, Cross-section, Area, Analysis and Comparison are now a tab strip on top
  of the panel they switch, instead of in the header
- **Area tab Mean band** shows the 10–90% range of every measurement in each bin, all platforms pooled, instead of the range between platform means (so one glider's month of profiles now has a band); the tooltip gives the value count, the CSV has `p10_all_values`/`p90_all_values`/`values`, and the context bar's Bin hint explains how each view bins
- **ONC token from the environment only**: the ONC scripts no longer carry a default token; set `ONC_TOKEN`
  (`.env.prod.api` for the scheduler, exported for host runs)
- **Tighter model-domain cut**: a clicked point now gets model data only when a model cell lies within 5 km
  (was 25 km), for SalishSeaCast and LiveOcean alike; farther out the charts show the out-of-domain message
- **Clearer platform list rows**: variables show as outlined chips on their own line, with the distance from the
  clicked point on the right as "N km away" (hover explains it), so it no longer reads as part of the variable list
- **Anomaly legend marks the isolated year**: clicking a year in Analysis > Anomaly's legend now bolds that
  entry and fades the others, as on the chart
- **One name, OceanECO**: "Ocean Environmental Conditions Observer" everywhere (CSV preamble, maintenance page,
  logo subtitle, Prefect deployment descriptions); the old "ocean acidification dashboard" name and taglines are gone
- **Clearer CSV headers**: model files cite the model (`# citation` lines); binned files say what each timestamp marks
  (`# time`), Explore's timeseries now states its bin; `depth` (unit row `m`) everywhere; model columns named after the model
  (`model_salishseacast`); differences named by sign (`model_minus_sensor`); Area `mean`/`n_obs`/`min_across_platforms`,
  Analysis envelope `*_across_years`, climatology `n_days_pooled`; Cross-Section's time carries its UTC offset
- **Seafloor button only in 3D**: the glider section and Area panels show it only while the map is tilted
- **New plots scroll into view**: adding an area (Area) or a variable (Analysis > Extremes) scrolls the stack
  to the new chart; Extremes panels keep at least 120 px and the stack scrolls instead of squeezing them
- **Area pane on two rows**: 3D and Seafloor move into the toolbar (they act on the focused area); each circle is a
  chip in the context bar (one area) or in its chart's top-left (several) whose popover moves it by typed centre,
  resizes, redraws or removes it, replacing the per-area head rows
- **One layout across the panes**: toolbars read view switches → view options → 3D/Seafloor → Auto colour →
  spinner, with create actions and Download at the right (Area's Auto colour and Seafloor moved left, its
  Seafloor beside the focused area's 3D, its bin a segmented switch like Explore's). Every pane has its context row on
  its own line, Analysis included (Field · Model · Point); the glider range and "Whole track" and the profiler
  Sections' paging moved into it. Side panels share one width and stat-row style (settings left, statistics right),
  numbers go through the variable's precision, coordinates read `48.123°N 123.123°W` and depths `12 m` everywhere,
  spinners and chart marks are neutral (no teal, amber or yellow), section labels are sentence case, and the
  profiler Sections show values in a tooltip like Explore's instead of a readout row
- **Area hides the vertical profile drawer** (and its map toolbar toggle): it showed the last clicked point,
  which read as the circle's profile; the drawer comes back as it was on leaving Area
- **Area platform colours**: gliders are violet and bottle casts teal (in the Area panel and the observation-period
  strip), so neither reads as the model's red any more.
- **Buttons**: text buttons outside the header (dialog Cancel/OK/Close, Reset, Clear, Details, Redraw, Whole track,
  the model About link, the colour bar unit picker) and the heatmap Auto colour button are outlined like the rest
  of the app, so they no longer read as plain text; Auto colour sits on the left of its toolbar
- **Glider and Argo sections**: a cursor line with a **+** above it follows the mouse; click the + to
  add that profile to the comparison (Shift-click still works), so comparing profiles no longer needs a hidden shortcut
- **Profiler depth sections** (Comparison) match the glider view: a model − sensor panel on the
  blue-white-red scale under the model and sensor panels, and bias by depth with bias, r, RMSE and
  n over the whole window beside them, in place of the stats at one marked depth. The panels now
  share the pane's height (they were stuck at 200 px each).
- **Comparison tabs follow the platform**: gliders and Argo floats get Sections and Scatter;
  profilers Sections, Scatter, Timeseries and Seasonal Cycle; moorings Timeseries, Scatter and
  Seasonal Cycle. Each kind opens on its first tab. The depth platforms' Scatter plots model vs
  observation over every matched cell in the window, coloured by depth, with a 1:1 line, a fit and
  bias, r, RMSE and n.
- **Profilers open on their depth section** in Explore (Sensor depth), as gliders do. The map
  depth only moves to the profiler's casts in Timeseries.
- **SalishSeaCast bottom layer**: SSC now stores its bottom as `depth = -1` rows (each cell's
  deepest value per variable), like LiveOcean, and the image step renders `bottom.webp` again.
  "Bottom" is back in SSC's depth list, and daily/monthly bottom maps render on demand. Ingest
  writes the rows; `python -m shared.ssc_schema` backfills existing data.
- **Near-bottom sensors open on the bottom map**: selecting a fixed sensor whose nearest model
  level is its cell's deepest one (or under the model seabed, as before) moves the map layer to
  the bottom, for both models.
- **Profilers open at a depth they cover**: selecting a profiling sensor (e.g. NPBY2) from a level
  it has no readings at in the chart's window moves the map layer to the level where it has the
  most. If a level is picked later that it misses, Explore's context bar says so, with a button
  back to that level.
- **Sensor with no data in the chart's range**: Explore's context bar says so and gives the
  sensor's record span (e.g. "no data in this range — has Feb 2012 – Oct 2025"); the window
  stays where it is. A historic profiler's depth snap now waits for a window with casts.
- **Bias by depth** (Comparison sections) is drawn in neutral grey instead of the model's red, so
  the model − observation difference no longer reads as a model series.

### Changed
- **Point snapshot follows the map's time**: each variable card now shows the model and sensor
  value for the map's selected instant (or its daily/monthly mean in those bin modes), depth and
  point, instead of the latest values with a 72 h sparkline. `/pointSnapshot` takes the map's
  `dt` in place of `to`/`hours` and returns one value per variable.
- The API reads the bottom from the stored -1 rows for every source; the SSC-only per-cell
  "deepest level" fallbacks (timeseries, min/max, depth profile, climatology) are gone.
- **Live vs historic markers are colour-blind safe**: every observation marker is now sensor
  blue, filled when live and hollow (a blue outline on a white keyline) when it holds past
  data only, instead of green vs blue, which looked alike to colour-blind users and in
  greyscale. The map key, spiderfy, sensor list dots and sensor dialog follow suit; glider
  tracks are plain blue.
- **Sensor list**: "Live first" now orders each group by most recent reading; the age reads
  "25 days" instead of "25 d", and glider ages get a last-reading tooltip. The filter's
  *Merge deployments* section is hidden while no listed sensors would merge.

### Added
- **Sensor list key**: a line under the observation-period filter says what the filled and
  hollow status dots mean on the current tab (stations: data in the last 14 days; gliders:
  on mission; Argo: a profile in the last 30 days). It replaces the dots' hover text.
- **Staging deploy**: `docker-compose.prod.api.yml` run as project `oa-staging` with
  `.env.staging.api` brings up api, db-ch and its own tunnel, with no schedulers, backup or
  sync. The two schedulers moved to the `scheduled` profile, so prod's env file now needs
  `COMPOSE_PROFILES=scheduled`. Replaces the shared-db `docker-compose.staging.api.yml`.
  db-ch's host ports (`CH_HTTP_PORT`, `CH_NATIVE_PORT`) and memory cap (`CH_MEM_LIMIT`) are
  now settable, so staging can run beside prod on one machine.
- **Area tab**: draw a circle on the map, set a depth range, and get every visible
  observation of a variable inside it for the observation period: moorings and sensors,
  gliders and ship casts together (`/obsArea`). Plot every platform's points, or a mean
  across platforms per time bin that counts each platform once; both export as CSV.
  Its "3D" button tilts the map onto the box: a cylinder over the depth range, the
  seafloor around it, and every observation as a dot at its depth.
- **DFO IOS moorings** from CIOOS Pacific (`IOS_CTD_Moorings`): ~580 instrument
  deployments as sensors (`sensors/catalog_ios.yml`, generated by
  `discover_ios_moorings.py`), harvested once since the files are delayed-mode.
- **Display-time deployment merging**: redeployments of a site show as one sensor under
  a distance/depth tolerance the user sets in the sensor list's filters (default 500 m /
  ±5 m). Storage keeps every deployment, and the API reads a merge as one sensor.
- **Observation period filter**: one date selection for sensors, gliders and ship casts
  (the model follows the map date): a year range brushed on a per-year coverage strip,
  relative presets, months and seasons, ±N days around the map date (once or in every
  year), and day/night. Glider tracks are cut to the matching stretches, and Explore's
  timeseries greys out (and its CSV drops) sensor data outside it.
- **Argo floats**: profiles in the Canadian Pacific (out to Station P) and Beaufort
  Sea since 2001 (`argo_to_ch.py`, `/argo`), including BGC oxygen, nitrate, pH and
  chlorophyll. An Argo tab beside Gliders lists the floats; each is a marker at its
  latest fix, selecting one draws its track and opens its depth section in Explore, and
  its profiles join the Area tab and the observation-period filter.
- **Glider and Argo profiles in the profile drawer**: click the section to pin a profile
  (Shift-click to compare up to five, each colour-matched on the section, map and chart),
  hover for a dashed preview, with the model's profile overlaid where it covers the latest.
- **Ship casts layer**: DFO IOS CTD and rosette-bottle casts (`ios_casts_to_ch.py`,
  `/casts`, `/castProfile`), clustered on the map for the observation period, with a
  vertical-profile drawer view of any variable's profile (incl. nutrients and chlorophyll) and the
  model's profile overlaid where the model has data.
- Extremes: the percentile threshold is adjustable (one tail size for every condition: 10 = the 90th percentile above, the 10th below).

### Changed
- Two icon-only buttons now say what they do: area **Redraw** and comparison sensor
  **Details**.
- Every hover hint is now a Nuxt UI tooltip (was the browser's `title`, ~1 s and unstyled),
  shown after 200 ms and wrapping long text. Hints on disabled controls (the Comparison tab,
  Add area, Add variable, Download) now show too, saying why they're unavailable.
- The header's version badge is read from `front/package.json` at build time
  (`NUXT_PUBLIC_VERSION` removed).
- The point-snapshot cards always show the last 72 h up to the latest model data, whatever
  date the map is on.
- **Colours**: the interface no longer has an amber accent; selection and main buttons are
  neutral, so colour always means data. Model series are back to v1's soft red; sensors stay blue.
- Labels are sentence case instead of small capitals, and monospace is kept for plain numbers.

### Removed
- The cast profile's ✕ button: it only deselected the cast; clicking the map does the same.
- Cloudflare Pages deploy workflow (`.github/workflows/deploy.yml`); the frontend deploys on Vercel.
- The first-visit "Beta Version Notice" dialog.

### Fixed
- **Timeseries value axis**: labels no longer repeat (11, 11, 10, 10) when a series has gaps; empty readings counted as 0 and dropped the axis's decimals.
- **Stacked casts**: more than eight casts on one spot (a repeat station can hold over a hundred) open a scrolling list, latest first, instead of an unreadable fan; Shift-click keeps the list or fan open to add several to the comparison.
- **Picking an old cast froze the app**: the left list rendered every row down to it; the drawer's casts now lead the list instead, and the cast list is no longer deeply reactive (a deep watcher walked all 20,000 casts on each pick).
- **3D curtain for observation-only variables**: an Argo float or glider with chlorophyll (or any variable the model lacks) selected now hangs its curtain under the track, coloured with the variable's default colormap like its Explore section, instead of showing nothing.
- **Profile drawer scrollbars**: pinning several glider, Argo or cast profiles no longer leaves the right drawer with stray vertical and horizontal scrollbars
- **Profile hover tooltips** (model, glider, Argo and cast profiles): the tooltip reads every shown profile at the cursor's depth; glider, Argo and CTD lines (drawn without dots) read on hover at all, and the model profile no longer snaps to the point nearest the cursor's value.
- **3D seafloor beyond the glider tracks**: the ETOPO fill now covers both Argo regions (Gulf of Alaska, Beaufort, 164–116°W, 41–80°N), so float curtains there sit on a seafloor; tile URLs carry a version so browsers drop the old immutable-cached tiles.
- **Area tab casts before 1970**: their times were binned into the wrong years (out to 2105)
- **Area tab zoom** stays put when switching Points/Mean/Depth or the time bin (kept as times in the share-link view state); a "Whole span" button in the toolbar zooms back out
- **Area tab with over ~5,000 ship casts in the circle** (e.g. an 85 km circle) failed with ClickHouse "Field value too long": the cast ids no longer travel as one query parameter
- **Number inputs scroll the right way**: the mouse wheel raised the value when scrolled down; up now raises it
- **Explore's glider/Argo view has a Download button** (the section as CSV); it was the only view without one
- **Comparison statistics colours**: bias sign, slope and residual-trend warnings used leftover Vuetify classes and never showed
- **Cross-section vertical profile**: a glider, cast or profiler column still selected from Explore no
  longer takes over the profile drawer outside Explore and Comparison, where it showed an empty pane.
- **Profiler section clicks update the vertical profile**: a click on Comparison's Sections now
  sets the map's instant and depth like Explore's, and on either view the profile drawer shows that
  column's sensor cast beside the model.
- **Glider and Argo section clicks move the map** like a profiler's: besides pinning the profile, a
  click sets the map's time to that profile and its depth to the nearest model level, drawn as a
  dashed line across the section. Comparison's profiler sections mark the clicked bin as Explore's do.
- **Glider section zoom**: a second wheel-zoom on Explore's Glider section could set an inverted
  window (end before start), blanking the section and the map highlight; the window is now read
  from the zoom state instead of converted pixels.
- A profiler's overlay in hourly bins was invisible: its few casts a day are lone points
  between empty bins, which a line draws nothing through. They now show as dots.
- Point snapshot cards no longer clip the sensor value against the card border: card rows grow to fit both values instead of squeezing to 44 px.
- Anomaly's day-of-year climatology CSV had empty p10/p90 columns.

## [1.2.5] — 2026-11-27

### Added
- **Nightly backup** of the API machine's ClickHouse tables and SSC tiles (`scripts/backup.sh`:
  FREEZE + rsync, so the database stays online), run as the `OceanECO-backup` Prefect flow by
  the new `backup-scheduler` service.
- Sample env files without secrets (`.env.dev.example`, `.env.prod.api.example`,
  `.env.process.remote.example`).

### Fixed
- SSC sync no longer fails on long imports: `/admin/syncHourly` and `/admin/syncDaily` are
  triggered over SSH on the API host instead of through Cloudflare, whose proxy timed out (524)
  after ~100 s.

### Removed
- `deploy.sh` and its branch-based deploy flow.

## [1.2.4] — 2026-11-27

### Fixed
- **Explore timeseries** plots model, sensor and climatology together again.
- **SQL injection** closed in the sensor and climatology reads.
- `/getProfile` drops NaN values instead of failing to serialise the response.
- Sensors image: only the uv cache is made writable, not all of `/app`.

## [1.2.3] — 2026-11-25

### Changed
- Season buttons show the full month names on hover.

### Fixed
- Explore: switching to hourly jumps to the latest data, with a notice above the map info box;
  the range label shows the year in every bin mode.

## [1.2.2] — 2026-11-24

### Fixed
- Explore timeseries x-axis ticks fall on the app timezone, with labels suited to the bin mode.

## [1.2.1] — 2026-11-24

### Added
- Adjustable percentile threshold in Analysis → Extreme Events.
- Feedback Survey link on the About page.

### Fixed
- Switching bin mode in Explore keeps the selected instant in view.
- Colour bar "Reset to Defaults" also restores the default palette.

## [1.2.0] — 2026-11-24

### Added
- **In-app User Guide** (`/guide`) with tutorial videos served by the API.
- **API/database status** in the header: `GET /health`, an indicator and an outage/recovery banner.
- **Nitrate, diatoms and flagellates** — downloaded, stored and served alongside the other
  eight SalishSeaCast variables (ERDDAP biology dataset), back to 2007.
- **Daily surface tiles** — the pipeline renders each date's 0.5 m daily-mean tile per
  variable after ingest and syncs it with the hourly ones.
- **Hourly retention** — the API keeps 92 days of hourly rows and tiles
  (`SSC_HOURLY_RETENTION_DAYS`), pruning after each successful hourly sync; `/variables`
  offers only those hours. Daily data is kept.
- Ingest backfill (`--variables`, `--daily-only`) with a fallback to the yearly NC archive;
  `image --surface-only`.
- Dissolved oxygen and salinity sources for ONC profilers.
- Cloudflare tunnel as the API's public ingress, and a Vercel maintenance-mode middleware.

### Changed
- **Integer model storage** — `SalishSeaCast_hourly`/`_daily` store each variable as
  `{var}_q` Int32 = round(value / precision) with decoding ALIAS columns, so readers are
  unchanged. Daily keeps means only, partitioned by year; 2007–2026 rebuilt from the NC
  archive in ~200 GB. One DDL for process and API in `shared/ssc_schema.py`.
- **Ingest rewritten** — block reads and Native inserts (~90 s, ~5 GB a day); rerunning a
  date replaces its rows instead of duplicating them. Sync exports stream to disk.
- **Compressed downloads** — ERDDAP NetCDF is stored as netCDF-4 deflate 4 (lossless,
  ~8× smaller).
- **Climatology** — min/max are now the range of daily means across years, computed on the
  fly from the daily table.
- **Model statistics are daily means** — Analysis Overview offers Min/Max only for sensor
  series, and Comparison drops the model min/max lines and CSV columns;
  `/analysis/timeseries` returns 400 for any other model statistic. Analysis variable
  pickers and labels come from `variable_config.yml`, so the three new variables appear.
- ClickHouse host port moved from 9000 to 9013.

### Fixed
- Model tiles: NC `(gridY, gridX)` slices aligned with the `(gridX, gridY)` grid.
- Explore's time-depth window includes the latest data bin.
- Sync no longer reports success when no local rows were ingested.
- Map layers stay consistent when a tile image fails to load.
- ONC profiler backfill fetches one day per request with a longer timeout; ERDDAP 404
  "no matching results" is treated as empty.

## [1.0.1] — 2026-10-27

### Added
- `ROADMAP.md` for tracking feature ideas.

### Fixed
- Explore plots sensor data past the model's last timestamp.

## [1.0.0] — 2026-10-20

### Added
- **Compare instruments** — every ONC instrument is stored as its own series
  (`sensor_timeseries.source`); readers merge them by priority, and a toggle on the selected
  sensor's card overlays each instrument in Explore with a difference panel.
- **Cursor Value** overlay — reads the model value under the mouse from the map tile.
- Yarrow Point profiler (variable-depth sensors in `onc_to_ch.py`).
- Bin mode on `TimeseriesChart` for time formatting.

### Changed
- **Usage analytics moved to Umami** — the frontend now reports to the shared CIOOS
  Pacific Umami server (`NUXT_PUBLIC_UMAMI_WEBSITE_ID`); same custom events as before.
- Sensors are defined only in `sensors/catalog_*.yml` (`catalog.yaml` retired).
- DFO MEDS sensors marked inactive.
- Chart polish in Timeseries, Climatology, Correlation, Trend and Comparison.

### Fixed
- ONC fetches no longer drop the oldest history past 100k rows.
- Depth of the Profiling Instrument Package; Fraser River Delta sensor ID on the About page.

### Removed
- **PostHog** on both frontend (`posthog-js`, `X-PostHog-Distinct-Id` header) and API
  (`posthog_helpers.py`, per-endpoint `capture_event`); the API no longer sends analytics.

## [0.4.4] — 2026-09-29

### Changed
- Sensor information layout and loading indicators; restyled About and case study pages.

### Fixed
- Prefect API URL points at the new pipeline endpoint.

## [0.4.3] — 2026-09-25

### Added
- **Prefect scheduling** — flow `oceaneco-ssc-pipeline` runs the SSC pipeline on a cron
  with overlapping runs cancelled, reporting to the shared CIOOS Pacific Prefect server;
  sensor ingestion flows for ERDDAP and ONC.

## [0.4.2] — 2026-09-16

### Added
- Model and sensor layer toggles in the map overlays.

### Fixed
- Depth of the Bamfield Marine Sciences Centre CO2 sensor (20 m, was −1).

## [0.4.1] — 2026-09-08

### Added
- **Share links** — the entire view (tab, coordinate, variable, depth, instant, drawn
  cross-section line, per-tab control state) encodes into a `#s=` URL fragment via
  `composables/useShareState.ts`, compressed with the platform's own `CompressionStream`.
- **`useViewState` / `useChartZoom`** — namespaced per-view state bag in the Pinia store so
  per-tab controls and chart zoom extents become shareable without schema changes.
- **DFO MEDS buoy catalog** (`sensors/catalog_dfo_meds.yml`) and extra ERDDAP fetch
  constraints for more reliable sensor ingestion.
- Disabled states and explanatory tooltips across controls that require a prior selection.

### Changed
- **Variable-aware value rounding** — `formatDisplayValue()` is now the single rounding
  answer for every tooltip, axis label and readout, derived from `variable_config.yml`
  precision in the currently displayed unit.
- **Machine-readable CSV preamble** — provenance lines are emitted as `# label,value`
  two-column CSV, with `latitude`/`longitude` on their own rows and units moved to a
  second header row instead of being baked into column names.
- Legend swatches pinned to one style app-wide via the shared ECharts dark theme.

## [0.4.1-nuxtui] — 2026-08-28

### Added
- **CSV export across the app** — `composables/useCsvExport.ts` + `DownloadButton.vue`,
  replacing ECharts' read-only `dataView` toolbox. One control per host view, datasets
  built from source data so files keep full precision.

### Changed
- **Migrated the frontend from Vuetify to Nuxt UI v4** (Tailwind v4 + Reka UI), including
  a full overlays/button refactor and `UAlert`s given proper `description` messaging.
- Reworked climate data extraction and its error handling.

## [0.4.0] — 2026-08-19

### Added
- **Cross-Section pane** — new `POST /crossSection` endpoint plus `CrossSectionPanel.vue`,
  rendering the model's depth-vs-distance grid along a polyline drawn on the map, with
  numbered vertex markers and KD-tree nearest-cell snapping.
- **Time-Depth (Hovmöller) heatmap** — `depth/TimeDepthHeatmap.vue` as an ECharts `custom`
  series, with a bin-mode-aware vertical-profile drawer and a crosshair readout.
- **`ChartContextBar`** — per-source context items (Field/Model/Sensor/Range/Point) so a
  depth shown on a chart is never unattributed.
- **2021 heat dome case study** — first long-form narrative page under `pages/caseStudy/`.
- **Display-unit toggling** for variables, and `bin_mode` support on `/getMinMax` and
  `/extract_climateTimeseries`.
- In-process response caching for the extract endpoints; client-side request caching.
- Optional map place labels (off by default).

### Changed
- Unified datetime handling across components, aligning chart timestamps with the raster
  layer's instant and removing redundant duplicated state.

## [0.3.1] — 2026-08-05

### Added
- **Variable display registry** — `variable_config.yml`'s `name:` becomes the sole label
  source across every component.
- `MobileBlocker` component and a user-resizable footer with a drag handle.

### Changed
- Refactored control-panel layout.
- Improved buoy click resolution so adjacent stations no longer disambiguate incorrectly.

### Removed
- **Large dead-code cleanup campaign**: the orphaned model-evaluation (`getEval`) subsystem,
  dead API extract-handler boilerplate, superseded standalone process scripts, dead
  frontend composables/icons/plugins/prototype pages, stale root scripts and docs.

## [0.3.0] — 2026-07-28

The largest release: the database was replaced, the process pipeline rewritten, and
sensors became a first-class subsystem.

### Added
- **ClickHouse as the sole database** — `grid_SSC`, `SalishSeaCast_hourly`/`_daily`,
  `SalishSeaCast_status`, `sensors`/`sensor_timeseries`.
- **SalishSeaCast process pipeline** (`process/SSC/`) with a `check → download → compute →
  image → ingest → sync` state machine, remote-processing mode, and rsync-over-
  `cloudflared access ssh` transfer to the API machine (`POST /admin/syncHourly`).
- **Analysis Builder + advanced analysis modes** — trend significance, extreme events,
  compound stress, climatology anomalies, correlation; point and area (polygon) query modes.
- **Sensor subsystem** (`sensors/`) — ONC/ERDDAP ingestion, YAML catalogs, UUID sensor ids,
  variable-depth (profiler) support, map spiderfying, filtering, and a Sensor Analysis tab.
- **Depth Profile** component and `/getProfile` migrated to ClickHouse.
- **PostHog analytics** on both API and frontend, with `X-PostHog-Distinct-Id` correlation.
- Bathymetry vector tiles, palette picker, cursor coordinates, chart zoom persistence,
  historical range statistics, sticky legend highlighting, and the OceanECO logo/branding.

### Changed
- `/variables` and `/colormaps` migrated to ClickHouse; depth config simplified to plain
  numbers with an enforced tolerance instead of silent fallback.
- Area-mode support added to `/extractTimeseries`.

### Removed
- **Postgres and PostGIS entirely**, along with the Umami analytics stack and the
  deprecated `nc_jobs` migration scripts.

## [0.2.1] — 2026-06-23

### Changed
- **Renamed the app and all components from OAH to OceanECO.**
- Monthly climatology restored; timeseries chart info button added; map zoom-out extended.

## [0.2.0] — 2026-05-06

### Added
- **Control panel architecture** — variable selection, colorbar settings (nouislider),
  sensor list, and a toggleable panel.
- `TimeseriesChart.vue` extracted from the landing page; `TimeControls` with a date picker
  and 24-hour stepping.
- Sensor management: ONC/ERDDAP fetch scripts, variable mapping/conversion, netCDF4 storage.
- Cloudflare Pages deployment via GitHub Actions.
- CIOOS/MEOPAR branding, buoy map icons, animated map-click marker, redesigned About page.

### Changed
- Upgraded to Vuetify 4; `moment` → `moment-timezone`.
- Resolved the long-standing NetCDF read/lock contention issue.

## [0.1.0] — 2026-04-10

Initial working dashboard.

### Added
- **API** (FastAPI) — `/extractTimeseries` with depth and date-range support,
  `/extract_climateTimeseries`, `/getProfile`, `/getMinMax`, `/sensorTimeseries`, and a
  model-evaluation endpoint, all behind a `ProcessPoolExecutor` with concurrency limits.
- **Frontend** (Nuxt + Vuetify + MapboxGL) — map, depth slider, colorbar select, vertical
  profile drawer, model-evaluation and About pages, dark theme.
- **Process pipeline** — ERDDAP download, PyCO2SYS carbonate-system computation (pH,
  Ω aragonite), `nc_jobs` state tracking in Postgres, bottom-layer extraction.
- **Tile rendering** — `nc2tile.py` curvilinear → Web-Mercator reprojection, PNG → WebP.
- Bathymetry contours and raster tiles; Mapbox integration.
- Postgres-backed storage with backup/restore/migrate helpers, and Docker Compose dev +
  production configurations.
