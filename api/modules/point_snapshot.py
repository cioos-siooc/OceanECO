#!/usr/bin/env python3
"""point_snapshot.py

Every variable at one point, for the frontend's point snapshot: the model's
variables at the map's depth, plus the selected sensor's own variables, each
as one value for the map's time bin. `dt` has the map tile's shape
(extract_image.resolve_bin_mode): an hourly instant reads that model step,
`YYYY-MM-DD` the daily mean, `YYYY-MM` the mean of that month's daily means.

The model side is a single query — all variables are columns of the same
row, so one read at the nearest cell and level returns them together. The
sensor side reuses extract_sensor_timeseries per variable (so instruments
merge by the same priority as everywhere else) and averages the readings in
the bin; a bin with none is None.

Values are in canonical units (variable_config.yml `unit`); the frontend
converts for display.
"""
from __future__ import annotations

import json
import math
from datetime import datetime, timedelta
from typing import Optional

from modules.clickhouse_helpers import get_ch_client
from modules.extractTimeseries import (
    ALLOWED_VARIABLES,
    DAILY_TABLE_BY_SOURCE,
    DATA_TABLE_BY_SOURCE,
    GRID_TABLE_BY_SOURCE,
    SOURCES,
    OutsideDomainError,
    _find_nearest_grid_point,
    _resolve_depth,
)
from modules.extractSensorTimeseries import extract_sensor_timeseries, id_filter
from modules.extract_image import _time_param_for, resolve_bin_mode
from modules.ship_casts import variable_meta

# Fixed order so the response (and the frontend's cards) read the same way
# every time; each source answers with the ones it has (snapshot_variables).
SNAPSHOT_VARIABLES = [
    "temperature",
    "salinity",
    "ph_total",
    "dissolved_oxygen",
    "omega_arag",
    "omega_cal",
    "dissolved_inorganic_carbon",
    "total_alkalinity",
    "nitrate",
    "phytoplankton",
    "diatoms",
    "flagellates",
]
assert set(SNAPSHOT_VARIABLES) == ALLOWED_VARIABLES


def snapshot_variables(source: str) -> list[str]:
    return [v for v in SNAPSHOT_VARIABLES if v in SOURCES[source]["variables"]]



def _clean(v) -> Optional[float]:
    if v is None:
        return None
    f = float(v)
    return None if math.isnan(f) else f


def _bin_window(source: str, dt: str) -> tuple[str, datetime, datetime]:
    """(bin_mode, start, end) of the bin `dt` names, end exclusive. An hourly
    bin is the model step centred on the instant."""
    mode = resolve_bin_mode(dt)
    t = _time_param_for(mode, dt)
    if mode == "daily":
        start = datetime(t.year, t.month, t.day)
        return mode, start, start + timedelta(days=1)
    if mode == "monthly":
        start = datetime(t.year, t.month, 1)
        return mode, start, datetime(t.year + (t.month == 12), t.month % 12 + 1, 1)
    half = timedelta(hours=SOURCES[source]["step_hours"]) / 2
    return mode, t - half, t + half


def _model_snapshot(client, source: str, lat: float, lon: float, depth: float,
                    mode: str, start: datetime, end: datetime) -> dict:
    hourly = mode == "hourly"
    table = DATA_TABLE_BY_SOURCE[source] if hourly else DAILY_TABLE_BY_SOURCE[source]
    variables = snapshot_variables(source)
    grid_x, grid_y, grid_lat, grid_lon, dist_km = _find_nearest_grid_point(
        client, GRID_TABLE_BY_SOURCE[source], lat, lon, source=source)
    depth_sel = _resolve_depth(client, table, grid_x, grid_y, depth)
    grid = {"lat": grid_lat, "lon": grid_lon, "distanceKm": round(dist_km, 2)}
    if depth_sel is None:
        # Deeper than this cell's water column: no values, not an error.
        return {"depth": None, "grid": grid, "values": {v: None for v in variables}}

    # avg also folds duplicated rows left by a re-ingestion.
    cols = ", ".join(f"avg({v}{'' if hourly else '_mean'})" for v in variables)
    rows = client.query(
        f"SELECT {cols} FROM {table} "
        f"WHERE gridX = %(gx)s AND gridY = %(gy)s AND depth = %(depth)s "
        f"AND time >= %(start)s AND time < %(end)s",
        parameters={"gx": grid_x, "gy": grid_y, "depth": depth_sel,
                    "start": start if hourly else start.date(), "end": end if hourly else end.date()},
    ).result_rows
    row = rows[0] if rows else [None] * len(variables)
    return {
        "depth": float(depth_sel),
        "grid": grid,
        "values": {var: _clean(row[i]) for i, var in enumerate(variables)},
    }


def _sensor_variables(client, sensor_id: str, source: str) -> list[str]:
    """Every registry variable this sensor measures, modelled or not: the
    source's snapshot order first, then the rest in registry order (keys of
    `sensors.variables`, which are canonical variable ids)."""
    rows = client.query(
        f"SELECT variables FROM sensors FINAL WHERE {id_filter(sensor_id, 'id')}"
    ).result_rows
    have = {k for (v,) in rows if v for k in json.loads(v)}
    first = snapshot_variables(source)
    return [v for v in first + [r for r in variable_meta() if r not in first] if v in have]


def _sensor_snapshot(client, source: str, sensor_id: str, sensor_depth: Optional[float],
                     model_depth: float, start: datetime, end: datetime) -> dict:
    # A profiler (depth -1 or unknown) is read at the model's depth, as the
    # Explore chart does; a fixed sensor at its own depth. The reported depth
    # is the catalog's (fixed) or the model level the casts were binned to
    # (profiler) — stored row depths aren't reliable for fixed sensors.
    is_profiler = sensor_depth is None or sensor_depth < 0
    query_depth = model_depth if is_profiler else sensor_depth
    out: dict = {"id": sensor_id, "depth": None if is_profiler else float(sensor_depth), "variables": {}}
    for var in _sensor_variables(client, sensor_id, source):
        try:
            series = extract_sensor_timeseries(
                sensor_id, var, start.isoformat(), (end - timedelta(seconds=1)).isoformat(),
                depth=query_depth, source=source)
        except FileNotFoundError:
            series = {"time": [], "value": [], "depth": None}
        if is_profiler and out["depth"] is None and series.get("depth") is not None:
            out["depth"] = float(series["depth"])
        vals = [v for v in series["value"] if v is not None and not math.isnan(v)]
        out["variables"][var] = sum(vals) / len(vals) if vals else None
    return out


def extract_point_snapshot(
    *,
    source: str,
    lat: float,
    lon: float,
    depth: float,
    dt: str,
    sensor_id: Optional[str] = None,
    sensor_depth: Optional[float] = None,
) -> dict:
    """Snapshot of every variable at (lat, lon) for the bin `dt` names.

    Returns ``{"dt", "binMode", "model", "modelError", "sensor"}``. ``model``
    is None (with ``modelError`` set to OutsideDomainError's payload) when the
    point is outside the model domain — the sensor half still answers.
    """
    if source not in SOURCES:
        raise ValueError(f"Unknown source '{source}'")
    mode, start, end = _bin_window(source, dt)

    client = get_ch_client()
    try:
        model, model_error = None, None
        try:
            model = _model_snapshot(client, source, lat, lon, depth, mode, start, end)
        except OutsideDomainError as exc:
            model_error = exc.to_payload()
        sensor = (_sensor_snapshot(client, source, sensor_id, sensor_depth, depth, start, end)
                  if sensor_id else None)
        return {"dt": dt, "binMode": mode, "model": model, "modelError": model_error, "sensor": sensor}
    finally:
        client.close()
