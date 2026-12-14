# CLAUDE.md

Guidance for Claude Code in this repository. Area details live in `docs/claude/`; read the relevant file before working there:
- `docs/claude/backend.md`: API endpoints, out-of-domain errors, process pipeline and Prefect, sensors, gliders
- `docs/claude/frontend.md`: theme, UI, chart, CSV and share-link conventions, feature map, analytics

## Services & Ports

Host ports come from `docker-compose.dev.yml`'s `${VAR:-default}` fallbacks, overridden by `.env.dev`:

| Service | Description | Port |
|---|---|---|
| `front` | Nuxt frontend | 9010 |
| `api` | FastAPI backend | 9011 |
| `db-ch` | ClickHouse | 9013 (HTTP), 9014 (native) |
| `process` | Data pipeline worker (the CLI) — dev only | — |
| `scheduler` | Prod only (`docker-compose.prod.process.yml`): `process` image serving `SSC/flows.py` to Prefect | — |
| `lo-scheduler` | Prod only (`docker-compose.prod.process.yml`): same image and settings as `scheduler`, serving `LO/flows.py` (LiveOcean) | — |
| `tunnel` | Prod only (`docker-compose.prod.api.yml`): cloudflared, the API's only public ingress (`CLOUDFLARE_TUNNEL_TOKEN`; dashboard hostname → `http://api:4000`); `api`'s host port is loopback-only | — |
| `sensors-scheduler` | Prod only (`docker-compose.prod.api.yml`, profile `scheduled`): `sensors` image serving `sensors/flows.py` (hourly ERDDAP/ONC ingestion, 3-hourly C-PROOF + IOOS Glider DAC gliders, daily ONC Community Fishers casts) | — |
| `backup-scheduler` | Prod only (`docker-compose.prod.api.yml`, profile `scheduled`): serves `backup/flows.py` (deployment `OceanECO-backup`, `BACKUP_CRON` default `0 3 * * *`), running `scripts/backup.sh`: FREEZE + rsync of every `default` MergeTree table, plus the SSC tiles, to `BACKUP_DEST` (`BACKUP_SSH`, key in the mounted `BACKUP_SSH_DIR`). Runs as root, host dirs mounted read-only at their host paths. `DRY=1` / flow param `dry_run` = rsync dry run. `BACKUP_TABLES=a,b` sends only those tables (dev → staging export); `scripts/restore_backup.sh BACKUP_DIR [TABLE...]` loads a copy into a db-ch, reloading only changed partitions on later runs | — |

Staging (internal testing before a release, on its own machine or beside prod from a separate clone) reuses `docker-compose.prod.api.yml` with `--env-file .env.staging.api`, which sets project `oa-staging`, its own host ports and `CH_MEM_LIMIT`: `api`, `db-ch` (a frozen copy of the data) and its own `tunnel`. `sensors-scheduler` and `backup-scheduler` are in the `scheduled` compose profile, which only `.env.prod.api` turns on (`COMPOSE_PROFILES=scheduled`), and staging's `SYNC_API_TOKEN` is a value no PROCESS machine holds.

Prefect is **prod-only**: all schedulers report to the shared https://pipelines.cioospacific.ca (the [cioos-pacific-pipeline](https://github.com/cioos-siooc/cioos-pacific-pipeline) stack; our flows are served by our own containers, not its `pipelines` work pool). Dev has no Prefect server or schedulers — run the CLI instead.

## Common Commands

```bash
docker compose -f docker-compose.dev.yml --env-file .env.dev up
```
**Always pass `--env-file`** (dev and prod). Without it, dev falls back to in-file defaults (front 3000, api 4000) and recreates dependent services on wrong ports; prod compose files `:?`-require `PREFECT_API_URL` and fail. Env files are gitignored; start from the committed `.env.dev.example` / `.env.prod.api.example` / `.env.process.remote.example` (keep them in sync when adding a variable).

```bash
cd front && npm run dev | npm run build | npm run lint   # lint errors fail CI (.github/workflows/lint.yml)
cd api && pytest tests/                      # or a single file, e.g. tests/test_extract_timeseries_all.py
docker compose -f docker-compose.dev.yml exec db-ch clickhouse-client --query "SHOW TABLES"
```

**Process CLI** — dev: the `process` container or uv; prod: `docker compose -f docker-compose.prod.process.yml --env-file .env.process.remote exec scheduler uv run python -m SSC.cli …` (or `run --rm scheduler …` while it's stopped):
```bash
python -m SSC.cli {check|download|compute|image|ingest|sync|run|status} [--date YYYY-MM-DD] [--limit N] [--workers N]
# check: [--init-days N]; download/image: [--variable VAR]; image: [--surface-only] (needs --date); run = all steps in order
# ingest backfill (bypasses SalishSeaCast_status; needs --date): [--variables temperature,V,...] [--daily-only]; reads per-day NC, else
#   the yearly {var}_{YYYY}.nc; replaces the date's rows (variables left out become NULL)
# rebuild-daily --year YYYY [--init] [--workers N] [--stage all|read|repair|insert] [--days N]
# rebuild-hourly --start D --end D [--workers N] [--init]
#   Bulk loads from the NC archive on the external drives, dev only: docker-compose.archive.yml (project -p oa-archive, service
#   `rebuild`, writes into the dev db-ch; dev stack up). rebuild-daily streams each yearly NC once into /scratch memmaps, then
#   inserts; rebuild-hourly runs ingest_day per date. Resumable via rebuild_log / rebuild_hourly_log.
#   Corrupt NC chunks ("NetCDF: HDF error") are logged in {var}.done; repair re-fetches them from the SSC ERDDAP,
#   rewrites them in the NC file in place (drives mounted rw), re-reads those variables. pH/Ω aren't on ERDDAP, so a
#   corrupt chunk there blocks the insert
```

## Architecture in brief
- **Data:** two models, declared in `shared/variable_config.yml`'s `sources:`: SalishSeaCast (hourly hindcast, daily NetCDF from ERDDAP, curvilinear sigma grid) and LiveOcean (UW 4-hourly, 3-day forecast; pipeline `process/LO/`, `python -m LO.cli …`, CLI only). Every model endpoint takes a `source` and resolves its tables from that config.
- **Storage** (`/opt/data/` in containers = `./data/` locally): `SalishSeaCast/nc/` raw NetCDF; `SalishSeaCast/images/` WebP tiles; `sensors/{id}/{sensorCategoryCode}.nc`; `cache/oa_grid_cache.npz` (grid, populated from `grid_SSC` on first use); `bathymetry/seafloor_tiles/` (seafloor tiles, built by `scripts/seafloor_tiles.sh`; `bathymetry/seafloor_src/` holds its downloads).
- **ClickHouse** (`db-ch`) is the sole database, and the API never reads NetCDF. Variable metadata lives in `shared/variable_config.yml` and `shared/colormaps.json`, not in a table.
- **Pipeline:** `process/SSC/cli.py`; each row in `SalishSeaCast_status` moves through download → compute → image → ingest → sync. Don't start a manual `SSC.cli run` while a scheduled one is in progress.
- **Frontend:** Nuxt 4, Nuxt UI v4 (Tailwind v4, Reka UI) and Pinia, dark mode only. Vuetify is gone, so don't reintroduce `v-*` components.

## Frontend rules that apply everywhere
- Use Nuxt UI components for anything interactive. Hover hints are `UTooltip`, never `title=` (too slow for users; a disabled button needs a wrapping span to show one). Icons come from the locally bundled MDI set, never the remote Iconify API.
- Charts are always ECharts, with colours from `config/palette.ts`'s `chart`. Never print a raw float: use `formatDisplayValue(varId, value, { unit })`, with the value already in display units.
- Never render a bare "Depth N m" (see Naming depths in `frontend.md`).
- All CSV downloads go through `useCsvExport.ts` and `ui/DownloadButton.vue`.
- Shareable state must live in `stores/main.ts`; per-tab control state goes through `useViewState(scope)`.
- Model raster tiles are value-packed, so keep them lossless with `base` 0.

## Python Environment
`process/`, `scripts/` use **uv** (`pyproject.toml` + `uv.lock`); `api/` uses pip + `requirements.txt`. Each has its own `.venv`.

## Version Logging
Releases are **git tags, not branches** (old `v*` release branches became tags on 2026-11-27). `front/package.json`'s `version` is the only version source: `nuxt.config.ts` puts it in `appConfig` for the header badge (no env var).
- **Every commit with a notable change** (feature, fix, removal, infra): add a bullet under `## [Unreleased]` at the top of `CHANGELOG.md` (Keep a Changelog: Added, Changed, Fixed, Removed) in the same commit. Docs-only commits need none.
- **When asked to release / tag vX.Y.Z** (SemVer; suggest the bump from `[Unreleased]`'s contents if not given):
  1. Rename `## [Unreleased]` to `## [X.Y.Z] — YYYY-MM-DD`, adding entries for any commits since the last tag (`git log vPREV..main`) that it misses.
  2. Set `version` in `front/package.json` and both root `version` fields in `front/package-lock.json` by hand (`npm install` rewrites unrelated lines).
  3. Commit on `main` as `chore(release): vX.Y.Z`, `git tag -a vX.Y.Z -m "vX.Y.Z"`, `git push origin main vX.Y.Z`.
  4. Summarize the key user-facing updates in ≤3 bullets.
- Never create a `vX.Y.Z` branch, and never move a pushed tag; a commit after a tag goes into the next release. A `release/X.Y` branch from a tag only when an old release needs a patch after `main` moved on.

## Roadmap
Feature ideas and planned work live in `ROADMAP.md` (Next / Later / Parked). When a roadmap item ships, remove it there and log it in `CHANGELOG.md`.