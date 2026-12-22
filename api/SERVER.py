import uvicorn
from fastapi import FastAPI, Header, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from typing import List, Literal, Optional, Tuple
from functools import partial
from contextlib import asynccontextmanager
import hmac
import os
import logging
import asyncio
from concurrent.futures import ProcessPoolExecutor
from datetime import datetime
import json
import gzip
from starlette.concurrency import run_in_threadpool
import numpy as np

from modules.extractTimeseries import extract_timeseries, OutsideDomainError, SOURCES
from modules.extract_profile import extract_profile
from modules.extract_climate_timeseries import extract_climate_timeseries
from modules.extractMinMax import extract_minmax
from modules.extractSensorTimeseries import extract_sensor_timeseries, variable_span
from modules.extract_depth_profile import extract_depth_profile
from modules.extract_cross_section import extract_cross_section
from modules.point_snapshot import extract_point_snapshot
from modules.gliders import list_gliders, list_argo, extract_glider_section, glider_profile
from modules.ship_casts import cast_years, list_casts, cast_profile, variable_meta
from modules.sensor_coverage import sensor_coverage
from modules.obs_area import obs_area
from modules.model_area import model_area
from modules.extract_image import generate_image
from modules.ocean_analysis import lookup_grid_cells_for_polygon, lookup_nearest_grid_cell, query_region_timeseries
from modules.sync_hourly import import_native_file, import_daily_native_file, SyncConflict, SyncError, SYNC_API_TOKEN
from modules import response_cache, sync_liveocean
from modules import admin as admin_module

async def run_in_process(func, *args, **kwargs):
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(_extract_executor, partial(func, *args, **kwargs))


@asynccontextmanager
async def extract_slot(label: str):
    """Acquire one concurrency slot for a blocking extract, releasing it on exit.

    Raises 429 if a slot isn't free within 10s; the slot is only released when
    it was actually acquired, so a timeout never over-releases the semaphore.
    """
    try:
        await asyncio.wait_for(_extract_semaphore.acquire(), timeout=10.0)
    except (asyncio.TimeoutError, Exception):
        logger.warning("Semaphore timeout in %s", label)
        raise HTTPException(status_code=429, detail="Too many concurrent extract requests, try again later")
    try:
        yield
    finally:
        _extract_semaphore.release()


def _require_source(source: str) -> None:
    """Reject a model source shared/variable_config.yml doesn't declare as 400."""
    if source not in SOURCES:
        logger.error(f"Unsupported source: {source}")
        raise HTTPException(status_code=400, detail=f"Unsupported source: {source}")


def _outside_domain_response(exc: OutsideDomainError) -> JSONResponse:
    """Turn an OutsideDomainError into a 400 the frontend can act on.

    Built by hand rather than raised as an HTTPException because we need a
    second top-level key beside `detail`: clicking a deep-ocean buoy outside
    the model domain is a normal thing to do, and the UI shows it as an
    informational note ("sensor data only") instead of a red error — but only
    if it can tell this case apart from a genuine failure. `detail` stays a
    plain sentence so the several call sites that just print
    `response.data.detail` keep working unchanged.
    """
    logger.info("Out-of-domain coordinate: %s", exc.message)
    return JSONResponse(
        status_code=400,
        content={"detail": exc.message, "error": exc.to_payload()},
    )





# Limit concurrent extract requests to avoid resource exhaustion (files + DB)
MAX_CONCURRENT_EXTRACTS = int(os.getenv("MAX_CONCURRENT_EXTRACTS", "4"))
_extract_semaphore = asyncio.Semaphore(MAX_CONCURRENT_EXTRACTS)
_extract_executor = ProcessPoolExecutor(max_workers=MAX_CONCURRENT_EXTRACTS)

# Hard cap (seconds) on how long a single blocking threadpool task may run.
# If a filesystem stall or bad file causes a thread to hang, this ensures the
# semaphore slot and the anyio threadpool slot are eventually released.
THREADPOOL_TIMEOUT = int(os.getenv("THREADPOOL_TIMEOUT", "120"))

# Configure logging
logging.basicConfig(
    level=logging.DEBUG,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

app = FastAPI()

# Add CORS middleware
# Use permissive origins for dev; in production restrict to known frontends.
app.add_middleware(
    CORSMiddleware,
    allow_origin_regex=".*",  # Matches any origin
    allow_credentials=True,   # Allow credentials (cookies, headers)
    allow_methods=["*"],
    allow_headers=["*"],
)

# User-guide clips (front/app/pages/guide), kept off the frontend's git/Vercel deploy. Range requests work, so seeking does.
app.mount("/videos", StaticFiles(directory=os.environ.get("GUIDE_VIDEO_DIR", "/opt/data/videos"), check_dir=False), name="videos")


app.include_router(admin_module.router, prefix="/manage")


@app.on_event("startup")
def _admin_schema():
    # /sensors reads the admin columns (note), so they must exist before the first visitor.
    try:
        admin_module._client().close()
    except Exception:
        logger.exception("Admin schema setup failed; retried on the first /manage call")


@app.get("/settings")
async def get_public_settings():
    """Notice banner and feature switches set in the admin dashboard; read by every visitor's app at load."""
    try:
        return await run_in_threadpool(admin_module.public_settings)
    except Exception:
        logger.exception("get_public_settings failed")
        return {"banner": None, "features": admin_module.SETTINGS_DEFAULTS["features"]}


# Explicit PNG route that sets cache-control for compatibility with Mapbox and browsers
SSC_IMAGE_DIR = os.environ.get("SSC_IMAGE_DIR", "/opt/data/SalishSeaCast/images")
# Where /admin/syncLiveOcean puts LiveOcean tiles (modules/sync_liveocean.py).
LO_IMAGE_DIR = os.environ.get("LO_IMAGE_DIR", "/opt/data/LiveOcean/images")


def _get_image_roots(source: str) -> list:
    """Return the image root directories to search when serving tiles; empty
    for an unknown source."""
    root = {"SalishSeaCast": SSC_IMAGE_DIR, "LiveOcean": LO_IMAGE_DIR}.get(source)
    return [root] if root else []




def _format_timeseries_result(result):
    import pandas as pd
    if isinstance(result, pd.DataFrame):
        def _clean(v):
            return None if (isinstance(v, float) and np.isnan(v)) else v
        return {
            "time": [t.isoformat() if hasattr(t, "isoformat") else t for t in result["time"].tolist()],
            "depth": result["depth"].tolist(),
            "value": [_clean(v) for v in result["value"].tolist()],
        }
    time, value = result
    time_list = [None if (isinstance(t, float) and np.isnan(t)) else t for t in time.tolist()]
    value_list = [None if (isinstance(v, float) and np.isnan(v)) else v for v in value.tolist()]
    return {"time": time_list, "value": value_list}



#######################################

@app.get("/")
async def read_root():
    print("DEBUG: Root endpoint hit (async)")
    return {"message": "Hello from OAH API!"}

#######################################

_HEALTH_DB_TIMEOUT_S = 5


def _ping_clickhouse():
    from modules.clickhouse_helpers import get_ch_client
    get_ch_client().command("SELECT 1")


@app.get("/health")
async def health():
    """Liveness for the frontend's status indicator: 200 when ClickHouse answers, else 503.

    Every data endpoint reads ClickHouse, so an API that is up with the
    database down still serves no data — the frontend reports the two apart.
    """
    try:
        await asyncio.wait_for(run_in_threadpool(_ping_clickhouse), timeout=_HEALTH_DB_TIMEOUT_S)
    except Exception as exc:
        logger.warning("health: ClickHouse unreachable: %s", exc)
        return JSONResponse(status_code=503, content={"status": "degraded", "database": "unreachable"})
    return {"status": "ok", "database": "ok"}

#######################################

@app.get("/variables/registry")
async def get_variable_registry():
    """Labels for every variable the app knows, modelled or observation-only
    (shared/variable_config.yml): the frontend's one variable list."""
    return variable_meta()

@app.get("/variables")
async def get_variables():
    """
    Return a list of variables with their min/max datetimes.
    """
    try:
        from modules.variables import get_variables as fetch_variables
        variables = await run_in_threadpool(fetch_variables)
        return variables
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("get_variables failed")
        raise HTTPException(status_code=500, detail=str(exc))


@app.get("/sensors")
async def get_sensors():
    """Return a list of sensors with their metadata from ClickHouse."""
    def _fetch():
        from modules.clickhouse_helpers import get_ch_client
        client = get_ch_client()
        result = client.query("""
            SELECT
                s.id, s.name, s.latitude, s.longitude, s.depth,
                s.device_config, s.variables, s.active,
                ts.first_data_at, ts.latest_data_at, ts.depth_min, ts.depth_max,
                s.source, s.organization, s.note
            FROM sensors AS s FINAL
            LEFT JOIN (
                SELECT sensor_id,
                       MIN(time) AS first_data_at,
                       MAX(time) AS latest_data_at,
                       MIN(depth) AS depth_min,
                       MAX(depth) AS depth_max
                FROM sensor_timeseries
                GROUP BY sensor_id
            ) ts ON ts.sensor_id = s.id
            WHERE s.active = 1
            SETTINGS join_use_nulls = 1
        """)
        sensors = []
        for row in result.result_rows:
            sensors.append({
                "id": str(row[0]),
                "name": row[1],
                "latitude": float(row[2]),
                "longitude": float(row[3]),
                "depth": float(row[4]),
                "device_config": json.loads(row[5]) if row[5] else {},
                "variables": json.loads(row[6]) if row[6] else {},
                "active": bool(row[7]),
                "first_data_at": row[8].isoformat() if row[8] else None,
                "latest_data_at": row[9].isoformat() if row[9] else None,
                "depth_min": float(row[10]) if row[10] is not None else None,
                "depth_max": float(row[11]) if row[11] is not None else None,
                "source": json.loads(row[12]) if row[12] else {},
                "organization": row[13] if row[13] else "",
                "note": row[14] or "",
            })
        return sensors

    try:
        return await run_in_threadpool(_fetch)
    except Exception as exc:
        logger.exception("get_sensors failed")
        raise HTTPException(status_code=500, detail=str(exc))

@app.get("/sensors/coverage")
async def get_sensor_coverage(request: Request):
    """Each sensor's months with data (YYYYMM), for the observation-period filter."""
    try:
        return _gzip_json(request, await run_in_threadpool(sensor_coverage))
    except Exception as exc:
        logger.exception("get_sensor_coverage failed")
        raise HTTPException(status_code=500, detail=str(exc))

#######################################

def _gzip_json(request: Request, payload) -> Response:
    """JSON, gzipped when the client takes it: glider tracks and sections run to hundreds of KB."""
    body = json.dumps(payload, separators=(",", ":")).encode()
    if "gzip" not in request.headers.get("accept-encoding", ""):
        return Response(body, media_type="application/json")
    return Response(gzip.compress(body, 5), media_type="application/json",
                    headers={"Content-Encoding": "gzip", "Vary": "Accept-Encoding"})


@app.get("/gliders")
async def get_gliders(request: Request):
    """C-PROOF glider deployments, each with its simplified track."""
    try:
        return _gzip_json(request, await run_in_threadpool(list_gliders))
    except Exception as exc:
        logger.exception("get_gliders failed")
        raise HTTPException(status_code=500, detail=str(exc))


@app.get("/argo")
async def get_argo(request: Request):
    """Argo floats in Canadian Pacific and Beaufort waters, in /gliders' shape (id "argo-<WMO>")."""
    try:
        return _gzip_json(request, await run_in_threadpool(list_argo))
    except Exception as exc:
        logger.exception("get_argo failed")
        raise HTTPException(status_code=500, detail=str(exc))


class gliderSectionRequest(BaseModel):
    deployment: str
    var: str
    # Profile-number window (inclusive); the whole deployment when omitted.
    start: Optional[int] = None
    end: Optional[int] = None
    # Model to sample at every column (`model`, rows x columns like `values`);
    # omit for the section alone. `model` is null (with `modelError`) where it has none.
    source: Optional[str] = None

@app.post("/gliderSection")
async def get_glider_section(request: gliderSectionRequest, http: Request):
    """One variable of one glider deployment (or a window of it) as an averaged depth x profile grid."""
    try:
        section = await run_in_threadpool(extract_glider_section, request.deployment, request.var,
                                          request.start, request.end, request.source)
        return _gzip_json(http, section)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except Exception as exc:
        logger.exception("get_glider_section failed")
        raise HTTPException(status_code=500, detail=str(exc))

#######################################

@app.get("/casts/years")
async def get_cast_years():
    """IOS ship-cast counts per year and kind (CTD / bottle), for the layer's period picker."""
    try:
        return await run_in_threadpool(cast_years)
    except Exception as exc:
        logger.exception("get_cast_years failed")
        raise HTTPException(status_code=500, detail=str(exc))


@app.get("/casts")
async def get_casts(request: Request, from_: Optional[str] = Query(None, alias="from"), to: Optional[str] = None,
                    months: Optional[str] = None, doy: Optional[int] = None, half: Optional[int] = None):
    """IOS ship casts matching the observation period, latest first, plus labels for their variables.

    `from <= time < to` (ISO dates, each optional), `months` a comma list of
    calendar months (1-12), `doy` ± `half` a day-of-year window in every year.
    """
    try:
        month_list = [int(m) for m in months.split(",") if m.strip()] if months else None
        return _gzip_json(request, await run_in_threadpool(list_casts, from_, to, month_list, doy, half))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception as exc:
        logger.exception("get_casts failed")
        raise HTTPException(status_code=500, detail=str(exc))


class castProfileRequest(BaseModel):
    castId: str
    # Model to compare with, and the one variable to read from it; omit both
    # for the cast alone. `model` is null (with `modelError`) where the model
    # has no data at the cast.
    source: Optional[str] = None
    modelVar: Optional[str] = None

@app.post("/castProfile")
async def get_cast_profile(request: castProfileRequest, http: Request):
    """One IOS ship cast: every variable's profile, optionally with the model's profile there."""
    try:
        result = await asyncio.wait_for(
            run_in_threadpool(cast_profile, request.castId, request.source, request.modelVar),
            timeout=THREADPOOL_TIMEOUT,
        )
        return _gzip_json(http, result)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except Exception as exc:
        logger.exception("get_cast_profile failed")
        raise HTTPException(status_code=500, detail=str(exc))

class gliderProfileRequest(BaseModel):
    deployment: str
    # The nearest existing profile is returned: numbers can skip.
    profile: int
    var: str
    # Model to overlay; omit for the profile alone.
    source: Optional[str] = None

@app.post("/gliderProfile")
async def get_glider_profile(request: gliderProfileRequest, http: Request):
    """One glider or Argo profile of one variable at full resolution, optionally with the model's profile there."""
    try:
        result = await asyncio.wait_for(
            run_in_threadpool(glider_profile, request.deployment, request.profile, request.var, request.source),
            timeout=THREADPOOL_TIMEOUT,
        )
        return _gzip_json(http, result)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except Exception as exc:
        logger.exception("get_glider_profile failed")
        raise HTTPException(status_code=500, detail=str(exc))

class obsAreaPeriod(BaseModel):
    # The observation period, resolved (obsFilter.ts's resolveObsFilter): ISO days, `to` exclusive.
    from_: Optional[str] = Field(None, alias="from")
    to: Optional[str] = None
    months: Optional[list[int]] = None
    doy: Optional[int] = None
    half: Optional[int] = None


class obsAreaRequest(BaseModel):
    variable: str
    lat: float
    lon: float
    radiusKm: float
    depthMin: float = 0
    depthMax: float = 12000
    period: obsAreaPeriod = obsAreaPeriod()
    diel: str = "all"
    # Only what the map shows: visible sensors' (or merges' member) ids,
    # visible glider deployments, and whether the cast layer is on.
    sensorIds: list[str] = []
    gliderIds: list[str] = []
    casts: bool = False
    bin: str = "auto"
    byDepth: bool = False
    source: str = "SalishSeaCast"  # model sampled at the observations
    # A named area's outline inside the circle, narrowing it: a (lon, lat) ring
    # or MultiPolygon coordinates (obs_area.check_polygon validates).
    polygon: Optional[list] = None


@app.post("/obsArea")
async def get_obs_area(request: obsAreaRequest, http: Request):
    """Every visible observation of one variable in a circle, depth range and observation period."""
    period = {"from": request.period.from_, "to": request.period.to, "months": request.period.months,
              "doy": request.period.doy, "half": request.period.half}
    try:
        result = await asyncio.wait_for(
            run_in_threadpool(obs_area, request.variable, request.lat, request.lon, request.radiusKm,
                              request.depthMin, request.depthMax, period, request.diel,
                              request.sensorIds, request.gliderIds, request.casts, request.bin,
                              request.byDepth, request.source, request.polygon),
            timeout=THREADPOOL_TIMEOUT,
        )
        return _gzip_json(http, result)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception as exc:
        logger.exception("get_obs_area failed")
        raise HTTPException(status_code=500, detail=str(exc))


class modelAreaRequest(BaseModel):
    variable: str
    lat: float
    lon: float
    radiusKm: float
    depthMin: float = 0
    depthMax: float = 12000
    source: str = "SalishSeaCast"
    polygon: Optional[list] = None  # as obsAreaRequest's


@app.post("/modelArea")
async def get_model_area(request: modelAreaRequest, http: Request):
    """The model averaged over a circle and depth range, daily over its record, with its climatology."""
    key = response_cache.make_key("modelArea", request)
    result = response_cache.get_model(key)
    try:
        if result is None:
            result = await asyncio.wait_for(
                run_in_threadpool(model_area, request.variable, request.lat, request.lon, request.radiusKm,
                                  request.depthMin, request.depthMax, request.source, request.polygon),
                timeout=THREADPOOL_TIMEOUT,
            )
            response_cache.set_model(key, result)
        return _gzip_json(http, result)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception as exc:
        logger.exception("get_model_area failed")
        raise HTTPException(status_code=500, detail=str(exc))

#######################################

@app.get('/colormaps')
async def get_colormaps():
    """Return all colormaps from shared/colormaps.json."""
    try:
        from shared.variable_config import load_colormaps
        return sorted(load_colormaps(), key=lambda c: c['name'])
    except Exception as exc:
        logger.exception('get_colormaps failed')
        raise HTTPException(status_code=500, detail=str(exc))

#######################################

class sensorTimeseriesRequest(BaseModel):
    sensorId: str  # UUID
    modelVariable: str  # model/canonical name, e.g. "dissolved_oxygen"
    fromDate: str
    toDate: str
    depth: Optional[float] = None
    source: Optional[str] = None  # model source, only needed to resolve depth for variable-depth sensors
    instrument: Optional[str] = None  # one instrument's series (sensor_timeseries.source); None = merged by priority

@app.post("/sensorTimeseries")
async def get_sensor_timeseries(request: sensorTimeseriesRequest):
    """Return sensor telemetry from ClickHouse sensor_timeseries.

    Accepts a canonical variable name and queries CH directly — no
    sensor-specific code resolution or NC file I/O needed.

    Response: { time: [iso...], value: [float|null,...] }
              or with depth axis: { time: [...], depth: [...], value: [...] }
    """
    key = response_cache.make_key("sensorTimeseries", request)
    cached = response_cache.get_sensor(key)
    if cached is not None:
        return cached
    async with extract_slot("sensorTimeseries"):
        try:
            result = await asyncio.wait_for(
                run_in_threadpool(
                    extract_sensor_timeseries,
                    request.sensorId,
                    request.modelVariable,
                    request.fromDate,
                    request.toDate,
                    request.depth,
                    request.source,
                    request.instrument,
                ),
                timeout=THREADPOOL_TIMEOUT,
            )
            # An empty window says where this variable's record is, for the chart's hint.
            if not result.get("time"):
                result["span"] = await run_in_threadpool(variable_span, request.sensorId, request.modelVariable)
            response_cache.set_sensor(key, result)
            return result
        except HTTPException:
            raise
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc))
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
        except Exception as exc:
            logger.exception("get_sensor_timeseries failed")
            raise HTTPException(status_code=500, detail=str(exc))

#######################################

class depthProfileRequest(BaseModel):
    source: str
    var: str
    lat: float
    lon: float
    fromDate: str
    toDate: str
    # Omit for a model-only grid (Depth tab); pass a sensor UUID to also get
    # that profiler's casts binned onto the same grid (Comparison tab).
    sensorId: Optional[str] = None
    # binHours is the legacy form, still accepted so an already-deployed
    # frontend keeps working against a newer API — the two deploy separately.
    # binMode supersedes it and is the only way to ask for monthly.
    binHours: Literal[1, 24] = 1
    binMode: Optional[Literal["hourly", "daily", "monthly"]] = None

@app.post("/depthProfile")
async def get_depth_profile(request: depthProfileRequest):
    """Build the model's time-depth (Hovmöller) grid at the cell nearest
    (lat, lon), optionally alongside a variable-depth sensor's casts binned
    onto that same grid — the Depth tab's model view and the Comparison tab's
    Depth Profile view respectively.

    Response: { time: [iso...], depths: [float...], model: [[float,...],...],
                sensor: [[float|null,...],...] | null }  — grids are depths x time;
                `sensor` is null when no sensorId was requested.
    """
    resolution = request.binMode or f"{request.binHours}h"
    logger.info(f"START depthProfile: {request.source}, {request.var}, sensor={request.sensorId}, lat={request.lat}, lon={request.lon}, from={request.fromDate}, to={request.toDate}, resolution={resolution}")
    is_sensor = request.sensorId is not None
    key = response_cache.make_key("depthProfile", request)
    cached = response_cache.get_sensor(key) if is_sensor else response_cache.get_model(key)
    if cached is not None:
        return cached
    async with extract_slot("depthProfile"):
        try:
            result = await asyncio.wait_for(
                run_in_threadpool(
                    extract_depth_profile,
                    source=request.source,
                    var=request.var,
                    sensor_id=request.sensorId,
                    lat=request.lat,
                    lon=request.lon,
                    from_date=request.fromDate,
                    to_date=request.toDate,
                    bin_hours=request.binHours,
                    bin_mode=request.binMode,
                ),
                timeout=THREADPOOL_TIMEOUT,
            )
            if is_sensor:
                response_cache.set_sensor(key, result)
            else:
                response_cache.set_model(key, result)
            logger.info(f"FINISH depthProfile: {request.var}, sensor={request.sensorId} - returned {len(result.get('depths', []))} depths x {len(result.get('time', []))} bins")
            return result
        except HTTPException:
            raise
        except OutsideDomainError as exc:
            return _outside_domain_response(exc)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
        except RuntimeError as exc:
            # Grid issues or an empty window are client errors. (Out-of-domain
            # coordinates are a RuntimeError subclass, already handled above.)
            if ("Grid table is empty" in str(exc)
                    or "No depth levels found" in str(exc) or "No model data found" in str(exc)):
                logger.warning(f"Depth profile request error: {exc}")
                raise HTTPException(status_code=400, detail=str(exc))
            logger.exception("extract_depth_profile failed with RuntimeError")
            raise HTTPException(status_code=500, detail=str(exc))
        except Exception as exc:
            logger.exception("get_depth_profile failed")
            raise HTTPException(status_code=500, detail=str(exc))

#######################################

class crossSectionRequest(BaseModel):
    source: str
    var: str
    # Polyline vertices as [(lat, lon), ...], >= 2 points.
    vertices: List[Tuple[float, float]]
    # A full timestamp for "hourly", "YYYY-MM-DD" for "daily", or "YYYY-MM"
    # for "monthly" — matching binMode.
    dt: str
    binMode: Literal["hourly", "daily", "monthly"]

@app.post("/crossSection")
async def get_cross_section(request: crossSectionRequest):
    """Build the model's depth-vs-distance grid along an arbitrary drawn
    polyline, at one time snapshot — the Cross-Section tab's spatial
    counterpart to the Depth tab's time-depth view.

    Response: { distances_km: [float...], depths: [float...],
                model: [[float,...],...], vertex_distances_km: [float...] }
                — model is depths x distance samples.
    """
    logger.info(
        f"START crossSection: {request.source}, {request.var}, vertices={len(request.vertices)}, "
        f"dt={request.dt}, binMode={request.binMode}"
    )
    key = response_cache.make_key("crossSection", request)
    cached = response_cache.get_model(key)
    if cached is not None:
        return cached
    async with extract_slot("crossSection"):
        try:
            result = await asyncio.wait_for(
                run_in_threadpool(
                    extract_cross_section,
                    source=request.source,
                    var=request.var,
                    vertices=request.vertices,
                    dt=request.dt,
                    bin_mode=request.binMode,
                ),
                timeout=THREADPOOL_TIMEOUT,
            )
            response_cache.set_model(key, result)
            logger.info(
                f"FINISH crossSection: {request.var} - returned {len(result.get('depths', []))} depths "
                f"x {len(result.get('distances_km', []))} samples"
            )
            return result
        except HTTPException:
            raise
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
        except RuntimeError as exc:
            # Out-of-domain/empty line-time combinations are client errors.
            if "No model data found" in str(exc):
                logger.warning(f"Cross section request error: {exc}")
                raise HTTPException(status_code=400, detail=str(exc))
            logger.exception("extract_cross_section failed with RuntimeError")
            raise HTTPException(status_code=500, detail=str(exc))
        except Exception as exc:
            logger.exception("get_cross_section failed")
            raise HTTPException(status_code=500, detail=str(exc))

#######################################

def _png_file_response(full_path: str) -> FileResponse:
    ext = os.path.splitext(full_path)[1]
    # Not immutable: a tile can be re-rendered in place (re-ingest, a deleted
    # bad tile regenerated on demand), so browsers must revalidate. The ETag
    # FileResponse derives from mtime+size changes whenever the file does.
    headers = {
        "Cache-Control": "public, max-age=3600",
        "Access-Control-Allow-Origin": "*",
        "Access-Control-Allow-Methods": "GET, OPTIONS",
        "Access-Control-Allow-Headers": "*",
        "Vary": "Origin",
    }
    media_type = "image/webp" if ext == '.webp' else "image/png"
    return FileResponse(full_path, media_type=media_type, headers=headers)


@app.get("/png/{source}/{var}/{dt}/{depth}")
async def get_png(source: str, var: str, dt: str, depth: str):
    """Serve a WebP/PNG tile for variable/datetime/depth.

    Most tiles are preprocessed ahead of time (see process/SSC's `image`
    step) and served directly below. For anything that step hasn't covered —
    historical dates it never ran for, and daily/monthly bin modes, which it
    never pre-renders at all (see CLAUDE.md) — this route falls back to
    rendering the tile on demand straight from ClickHouse (modules/
    extract_image.py) and caches it to disk at the same path, so only the
    first request for a given source/var/dt/depth pays the generation cost.
    `dt`'s shape alone decides hourly vs. daily vs. monthly (see
    extract_image.resolve_bin_mode) — no separate bin_mode param."""
    # Serve the PNG file for a specific variable, datetime, and depth
    safe_source = os.path.basename(source)
    safe_var = os.path.basename(var)
    safe_dt = os.path.basename(dt)
    safe_depth = depth # .replace('.', 'p')

    image_roots = _get_image_roots(safe_source)
    if not image_roots:
        raise HTTPException(status_code=400, detail=f"Unsupported source: {safe_source}")
    for image_root in image_roots:
        path = os.path.join(image_root, safe_var, safe_dt)
        for ext in ['.webp', '.png']:
            filename = f"{safe_depth}{ext}"
            full_path = os.path.join(path, filename)
            logger.debug(f"Checking for PNG/WebP file: {full_path}")

            exists = await run_in_threadpool(os.path.isfile, full_path)
            if exists:
                return _png_file_response(full_path)

    # Not pre-generated — try rendering it on demand from ClickHouse. Writes
    # into the image root so it's found by the fast path above on every
    # later request.
    generated_path = None
    async with extract_slot("get_png"):
        try:
            generated_path = await asyncio.wait_for(
                run_in_process(
                    generate_image, safe_source, safe_var, safe_dt, safe_depth,
                    image_roots[0] if image_roots else None,
                ),
                timeout=THREADPOOL_TIMEOUT,
            )
        except Exception:
            logger.exception(
                "On-demand image generation failed for %s/%s/%s/%s",
                safe_source, safe_var, safe_dt, safe_depth,
            )

    if generated_path:
        return _png_file_response(generated_path)

    raise HTTPException(status_code=404, detail=f"PNG not found for {var}/{dt}/{depth}")

@app.get("/vector/{z}/{x}/{y}.pbf")
async def get_vector(z: int, x: int, y: int):
    VECTOR_ROOT = os.environ.get("VECTOR_ROOT", "/opt/data/bathymetry/NONNA/tiles")
    # Serve the vector tile file for a specific variable, datetime, and depth with appropriate headers for caching
    safe_z = os.path.basename(str(z))
    safe_x = os.path.basename(str(x))
    safe_y = os.path.basename(str(y))
    path = os.path.join(VECTOR_ROOT, safe_z, safe_x)
    filename = f"{safe_y}.pbf"
    full_path = os.path.join(path, filename)
    
    # os.path.isfile is fast but still better in a thread if the FS is slow
    exists = await run_in_threadpool(os.path.isfile, full_path)
    if not exists:
        raise HTTPException(status_code=404, detail="Vector tile not found")
    
    headers = {
        "Cache-Control": "public, max-age=31536000, immutable",
        "Access-Control-Allow-Origin": "*",
        "Access-Control-Allow-Methods": "GET, OPTIONS",
        "Access-Control-Allow-Headers": "*",
        "Vary": "Origin",
        "ETag": f'"{full_path}-v1"',
    }
    return FileResponse(full_path, media_type="application/octet-stream", headers=headers)

@app.get("/raster_tiles/{z}/{x}/{y}.webp")
async def get_raster_tiles(z: int, x: int, y: int):
    RASTER_ROOT = os.environ.get("RASTER_TILES_ROOT", "/opt/data/bathymetry/NONNA/raster_tiles")
    # Serve the raster tile file for bathymetry with appropriate headers for caching
    safe_z = os.path.basename(str(z))
    safe_x = os.path.basename(str(x))
    safe_y = os.path.basename(str(y))
    path = os.path.join(RASTER_ROOT, safe_z, safe_x)
    filename = f"{safe_y}.webp"
    full_path = os.path.join(path, filename)
    
    # os.path.isfile is fast but still better in a thread if the FS is slow
    exists = await run_in_threadpool(os.path.isfile, full_path)
    if not exists:
        raise HTTPException(status_code=404, detail="Raster tile not found")
    
    headers = {
        "Cache-Control": "public, max-age=31536000, immutable",
        "Access-Control-Allow-Origin": "*",
        "Access-Control-Allow-Methods": "GET, OPTIONS",
        "Access-Control-Allow-Headers": "*",
        "Vary": "Origin",
        "ETag": f'"{full_path}-v1"',
    }
    return FileResponse(full_path, media_type="image/webp", headers=headers)


@app.get("/seafloor/{z}/{x}/{y}.webp")
async def get_seafloor_tiles(z: int, x: int, y: int):
    """Value-packed seafloor depth tiles (z5–10) for the glider curtain's 3D
    seafloor, built by scripts/cnvMaster_RGBcoded.py with --min-org -11000."""
    root = os.environ.get("SEAFLOOR_TILES_ROOT", "/opt/data/bathymetry/seafloor_tiles")
    full_path = os.path.join(root, str(z), str(x), f"{y}.webp")
    if not await run_in_threadpool(os.path.isfile, full_path):
        raise HTTPException(status_code=404, detail="Seafloor tile not found")
    headers = {
        "Cache-Control": "public, max-age=31536000, immutable",
        "Access-Control-Allow-Origin": "*",
        "ETag": f'"{full_path}-v1"',
    }
    return FileResponse(full_path, media_type="image/webp", headers=headers)


#######################################

class pointSnapshotRequest(BaseModel):
    source: str = "SalishSeaCast"
    lat: float
    lon: float
    depth: float                       # model depth (the map's level)
    dt: str                            # the map tile's dt: hourly instant, YYYY-MM-DD or YYYY-MM
    sensorId: Optional[str] = None     # selected sensor, if any
    sensorDepth: Optional[float] = None  # its depth; -1/None = profiler (read at `depth`)
    gliderId: Optional[str] = None     # selected glider deployment or Argo float, in the sensor's place
    profiles: Optional[Tuple[int, int]] = None  # its (first, last) profile; None = the latest by `dt`
    castId: Optional[str] = None       # selected ship cast, in the sensor's place
    depthSpan: Optional[float] = None  # section row height (m) to average its readings over

@app.post("/pointSnapshot")
async def fn_point_snapshot(request: pointSnapshotRequest):
    """Every variable at one point: the model's eight variables at `depth`
    and the selected sensor's own variables, each one value for the map's
    time bin `dt` (instant, day or month). Out-of-domain points return `model: null` with
    `modelError` (same payload as the 400s elsewhere) — the sensor half still
    answers, so this never 400s on location."""
    key = response_cache.make_key("pointSnapshot", request)
    cached = response_cache.get_model(key)
    if cached is not None:
        return cached
    async with extract_slot("pointSnapshot"):
        try:
            result = await asyncio.wait_for(
                run_in_threadpool(
                    partial(
                        extract_point_snapshot,
                        source=request.source,
                        lat=request.lat,
                        lon=request.lon,
                        depth=request.depth,
                        dt=request.dt,
                        sensor_id=request.sensorId,
                        sensor_depth=request.sensorDepth,
                        glider_id=request.gliderId,
                        profiles=request.profiles,
                        cast_id=request.castId,
                        depth_span=request.depthSpan,
                    )
                ),
                timeout=THREADPOOL_TIMEOUT,
            )
            response_cache.set_model(key, result)
            return result
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
        except Exception as exc:
            logger.exception("point_snapshot failed")
            raise HTTPException(status_code=500, detail=str(exc))

#######################################

class timeseriesRequest(BaseModel):
    source: str
    var: str
    # Either lat + lon (point mode) or polygon (area mode); at least one must be provided.
    lat: Optional[float] = None
    lon: Optional[float] = None
    polygon: Optional[List[Tuple[float, float]]] = None
    depth: Optional[float] = None
    fromDate: str
    toDate: str

@app.post("/extractTimeseries")
async def fn_extract_timeseries(request: timeseriesRequest):
    has_polygon = bool(request.polygon) and len(request.polygon) >= 3
    has_point = request.lat is not None and request.lon is not None
    if not has_polygon and not has_point:
        raise HTTPException(
            status_code=400,
            detail="Provide either a polygon (area mode) or lat + lon (point mode)."
        )

    location_desc = f"polygon({len(request.polygon or [])} pts)" if has_polygon else f"{request.lat}, {request.lon}"

    # Reject requests if we are already at concurrency limit
    logger.info(f"START extractTimeseries: {request.source}, {request.var}, {location_desc}, depth={request.depth}, from={request.fromDate}, to={request.toDate}")
    key = response_cache.make_key("extractTimeseries", request)
    cached = response_cache.get_model(key)
    if cached is not None:
        return cached
    async with extract_slot("extractTimeseries"):
        try:
            # use provided depth exactly (float value passed from frontend); None means all depths
            depth = float(request.depth) if request.depth is not None else None

            result = await asyncio.wait_for(
                run_in_process(
                    extract_timeseries,
                    source=request.source,
                    var=request.var,
                    lat=request.lat,
                    lon=request.lon,
                    polygon=request.polygon,
                    depth=depth,
                    from_date=request.fromDate,
                    to_date=request.toDate,
                ),
                timeout=THREADPOOL_TIMEOUT,
            )
            payload = _format_timeseries_result(result)
            response_cache.set_model(key, payload)
            logger.info(
                "FINISH extractTimeseries: %s, %s, depth=%s, from=%s, to=%s - returned %s points",
                request.var,
                location_desc,
                request.depth if request.depth is not None else "all",
                request.fromDate,
                request.toDate,
                len(payload.get("time", [])),
            )
            return payload
        except OutsideDomainError as exc:
            return _outside_domain_response(exc)
        except RuntimeError as exc:
            # Grid issues are client errors (400), not server errors (500).
            # (Out-of-domain coordinates are handled above.)
            if ("Grid table is empty" in str(exc)
                    or "does not cover any active marine grid cells" in str(exc)
                    or "No data available at depth" in str(exc)):
                logger.warning(f"Invalid coordinates: {exc}")
                raise HTTPException(status_code=400, detail=str(exc))
            # Other RuntimeErrors are unexpected, treat as 500
            logger.exception("extract_timeseries failed with RuntimeError")
            raise HTTPException(status_code=500, detail=str(exc))
        except Exception as exc:
            logger.exception("extract_timeseries failed")
            raise HTTPException(status_code=500, detail=str(exc))

#######################################

class climate_timeseriesRequest(BaseModel):
    var: str
    lat: float
    lon: float
    depth: float
    fromDate: str
    toDate: str
    bin_mode: str = 'daily'
    source: str = 'SalishSeaCast'

@app.post("/extract_climateTimeseries")
async def fn_extract_ClimateTimeseries(request: climate_timeseriesRequest):
    logger.info(f"START extract_climateTimeseries: {request.var} lat={request.lat}, lon={request.lon}, depth={request.depth}, fromDate={request.fromDate}, toDate={request.toDate}, bin_mode={request.bin_mode}")
    key = response_cache.make_key("extract_climateTimeseries", request)
    cached = response_cache.get_model(key)
    if cached is not None:
        return cached
    try:
        result = await run_in_threadpool(
            extract_climate_timeseries,
            lat=request.lat, lon=request.lon, variable=request.var,
            depth=request.depth, from_date=request.fromDate, to_date=request.toDate,
            bin_mode=request.bin_mode, source=request.source,
        )
        if result is None:
            logger.error("extract_climate_timeseries returned None")
            raise HTTPException(status_code=500, detail="Climatology extraction failed")

        response_cache.set_model(key, result)
        logger.info(f"FINISH extract_climateTimeseries: {request.var} lat={request.lat}, lon={request.lon}, depth={request.depth}, fromDate={request.fromDate}, toDate={request.toDate}")
        return result
    except HTTPException:
        raise
    except OutsideDomainError as exc:
        return _outside_domain_response(exc)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception as exc:
        logger.exception("extract_climate_timeseries failed")
        raise HTTPException(status_code=500, detail=str(exc))

#######################################

class minmaxRequest(BaseModel):
    source: str
    var: str
    dt: str
    depth: Optional[float] = None
    bin_mode: str = "hourly"
    north: Optional[float] = None
    south: Optional[float] = None
    east: Optional[float] = None
    west: Optional[float] = None

@app.post("/getMinMax")
async def fn_get_minmax(request: minmaxRequest):
    """Extract min and max values for a variable at a specific datetime and depth."""
    logger.info(f"START getMinMax: source={request.source}, var={request.var}, dt={request.dt}, depth={request.depth}")
    key = response_cache.make_key("getMinMax", request)
    cached = response_cache.get_model(key)
    if cached is not None:
        return cached
    async with extract_slot("getMinMax"):
        try:
            source = request.source
            var = request.var

            _require_source(source)

            # Parse datetime string (ISO format: YYYY-MM-DDTHH:mm:ss)
            dt = datetime.fromisoformat(request.dt.replace('Z', '+00:00'))

            min_val, max_val = await asyncio.wait_for(
                run_in_process(extract_minmax,
                    source=source,
                    var=var,
                    dt=dt,
                    depth=request.depth,
                    bin_mode=request.bin_mode,
                    north=request.north,
                    south=request.south,
                    east=request.east,
                    west=request.west),
                timeout=THREADPOOL_TIMEOUT,
            )

            result = {"min": min_val, "max": max_val}
            response_cache.set_model(key, result)
            logger.info(f"FINISH getMinMax: source={request.source}, var={request.var}, range=[{min_val}, {max_val}]")
            return result
        except HTTPException:
            raise
        except RuntimeError as exc:
            if "No data available for" in str(exc):
                logger.warning(f"No data for getMinMax: {exc}")
                raise HTTPException(status_code=400, detail=str(exc))
            logger.exception("getMinMax failed with RuntimeError")
            raise HTTPException(status_code=500, detail=str(exc))
        except Exception as exc:
            logger.exception("getMinMax failed")
            raise HTTPException(status_code=500, detail=str(exc))

#######################################

class profileRequest(BaseModel):
    source: str
    var: Optional[str] = None
    dt: str
    lat: float
    lng: float
    bin_mode: str = "hourly"

@app.post("/getProfile")
async def fn_get_profile(request: profileRequest):
    logger.info(f"START getProfile: source={request.source}, var={request.var}, lat={request.lat}, lng={request.lng}, dt={request.dt}, bin_mode={request.bin_mode}")
    key = response_cache.make_key("getProfile", request)
    cached = response_cache.get_model(key)
    if cached is not None:
        return cached
    async with extract_slot("getProfile"):
        try:
            source = request.source
            var = request.var or "temperature"  # Default to temperature if not specified
            lat = request.lat
            lng = request.lng
            dt = request.dt
            bin_mode = request.bin_mode

            _require_source(source)

            profile = await asyncio.wait_for(
                run_in_process(
                    extract_profile,
                    source=source,
                    var=var,
                    lat=lat,
                    lon=lng,
                    dt=dt,
                    bin_mode=bin_mode,
                ),
                timeout=THREADPOOL_TIMEOUT,
            )
            response_cache.set_model(key, profile)
            logger.info(f"FINISH getProfile: source={source}, var={var}, lat={lat}, lng={lng}, dt={dt}, bin_mode={bin_mode} - returned {len(profile)} points")
            return profile
        except HTTPException:
            raise
        except OutsideDomainError as exc:
            return _outside_domain_response(exc)
        except RuntimeError as exc:
            # Empty grid or unmatched time are client errors (400), not server
            # errors (500). (Out-of-domain coordinates are handled above.)
            if "Grid table is empty" in str(exc) or "No data available" in str(exc):
                logger.warning(f"Invalid coordinates/time: {exc}")
                raise HTTPException(status_code=400, detail=str(exc))
            # Other RuntimeErrors are unexpected, treat as 500
            logger.exception("extract_profile failed with RuntimeError")
            raise HTTPException(status_code=500, detail=str(exc))
        except Exception as exc:
            logger.exception("extract_profile failed")
            raise HTTPException(status_code=500, detail=str(exc))

#######################################


# ---------------------------------------------------------------------------
# Analysis Builder endpoints
# ---------------------------------------------------------------------------

class MetricSpec(BaseModel):
    variable: str
    stat: str

class AnalysisRequest(BaseModel):
    # Either a GeoJSON-style polygon [[lon, lat], ...] for area mode,
    # or lat + lon for point mode. At least one must be provided.
    polygon: Optional[List[Tuple[float, float]]] = None
    lat: Optional[float] = None
    lon: Optional[float] = None
    depth: float
    primaryMetric: MetricSpec
    temporal: dict
    source: str = "SalishSeaCast"

# ==============================================================================
# STREAMLINED ENDPOINT
# ==============================================================================
@app.post("/analysis/timeseries")
async def analysis_timeseries(request: AnalysisRequest):
    """Daily Timeseries for Analysis Builder.

    Accepts either:
      - polygon (area mode): aggregates all grid cells inside the polygon
      - lat + lon (point mode): uses the single nearest grid cell

    Returns a flat daily {time, value} series.
    """
    key = response_cache.make_key("analysis_timeseries", request)
    cached = response_cache.get_model(key)
    if cached is not None:
        return cached
    try:
        _require_source(request.source)
        has_polygon = request.polygon and len(request.polygon) >= 3
        has_point = request.lat is not None and request.lon is not None

        if not has_polygon and not has_point:
            raise HTTPException(
                status_code=400,
                detail="Provide either a polygon (area mode) or lat + lon (point mode)."
            )

        if has_polygon:
            grid_points = await run_in_threadpool(
                lookup_grid_cells_for_polygon,
                polygon_coords=request.polygon,
                source=request.source,
            )
            if not grid_points:
                raise HTTPException(
                    status_code=400,
                    detail="The selected polygon area does not cover any active marine grid cells."
                )
        else:
            grid_points = await run_in_threadpool(
                lookup_nearest_grid_cell,
                lat=request.lat,
                lon=request.lon,
                source=request.source,
            )

        result = await run_in_threadpool(
            query_region_timeseries,
            grid_points=grid_points,
            depth=request.depth,
            variable=request.primaryMetric.variable,
            stat=request.primaryMetric.stat,
            year_range=request.temporal["yearRange"],
            source=request.source,
        )
        response_cache.set_model(key, result)
        return result

    except HTTPException:
        raise
    except OutsideDomainError as exc:
        return _outside_domain_response(exc)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception as exc:
        logger.exception("analysis_timeseries failed")
        raise HTTPException(status_code=500, detail=str(exc))


#######################################


class SyncHourlyRequest(BaseModel):
    date: str  # YYYY-MM-DD
    expected_rows: int


@app.post("/admin/syncHourly")
async def sync_hourly(request: SyncHourlyRequest, authorization: Optional[str] = Header(None)):
    """Import a remote pipeline server's exported SalishSeaCast_hourly rows.

    Only accessible with a bearer token matching SYNC_API_TOKEN. The caller
    (process/SSC/sync.py) sends just the date — the expected Native-format
    file path is derived server-side from SSC_SYNC_STAGING_DIR, never taken
    from the request, to avoid trusting a caller-supplied path.
    """
    if not SYNC_API_TOKEN or not hmac.compare_digest((authorization or "").encode(), f"Bearer {SYNC_API_TOKEN}".encode()):
        raise HTTPException(status_code=401, detail="Unauthorized")

    try:
        result = await run_in_threadpool(import_native_file, request.date, request.expected_rows)
        response_cache.invalidate_all()
        return result
    except SyncConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    except SyncError as exc:
        logger.warning("sync_hourly rejected for date %s: %s", request.date, exc)
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception as exc:
        logger.exception("sync_hourly failed for date %s", request.date)
        raise HTTPException(status_code=500, detail=str(exc))


@app.post("/admin/syncDaily")
async def sync_daily(request: SyncHourlyRequest, authorization: Optional[str] = Header(None)):
    """Import a remote pipeline server's exported SalishSeaCast_daily rows.

    Counterpart to /admin/syncHourly — same bearer-token auth, same derived
    (never caller-supplied) staging path, but against the daily mean/min/max
    table and its own sync log.
    """
    if not SYNC_API_TOKEN or not hmac.compare_digest((authorization or "").encode(), f"Bearer {SYNC_API_TOKEN}".encode()):
        raise HTTPException(status_code=401, detail="Unauthorized")

    try:
        result = await run_in_threadpool(import_daily_native_file, request.date, request.expected_rows)
        response_cache.invalidate_all()
        return result
    except SyncConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    except SyncError as exc:
        logger.warning("sync_daily rejected for date %s: %s", request.date, exc)
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception as exc:
        logger.exception("sync_daily failed for date %s", request.date)
        raise HTTPException(status_code=500, detail=str(exc))


class SyncLiveOceanRequest(BaseModel):
    kind: Literal["grid", "day"]
    expected_rows: int
    date: Optional[str] = None       # valid day, YYYY-MM-DD (kind == "day")
    run_date: Optional[str] = None   # run that produced it (kind == "day")
    expected_daily_rows: int = 0


@app.post("/admin/syncLiveOcean")
async def sync_liveocean_route(request: SyncLiveOceanRequest, authorization: Optional[str] = Header(None)):
    """Import one LiveOcean valid day (or the grid) exported by
    process/LO/sync.py. Same bearer-token auth and server-derived file paths
    as /admin/syncHourly; 409 means this server already has the day from
    this run or a newer one (see modules/sync_liveocean.py)."""
    if not SYNC_API_TOKEN or not hmac.compare_digest((authorization or "").encode(), f"Bearer {SYNC_API_TOKEN}".encode()):
        raise HTTPException(status_code=401, detail="Unauthorized")
    if request.kind == "day" and not (request.date and request.run_date):
        raise HTTPException(status_code=400, detail="date and run_date are required for kind=day")
    try:
        if request.kind == "grid":
            result = await run_in_threadpool(sync_liveocean.import_grid, request.expected_rows)
        else:
            result = await run_in_threadpool(
                sync_liveocean.import_day, request.date, request.run_date,
                request.expected_rows, request.expected_daily_rows,
            )
        response_cache.invalidate_all()
        return result
    except SyncConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    except SyncError as exc:
        logger.warning("syncLiveOcean rejected (%s): %s", request, exc)
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception as exc:
        logger.exception("syncLiveOcean failed (%s)", request)
        raise HTTPException(status_code=500, detail=str(exc))


if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=4000)