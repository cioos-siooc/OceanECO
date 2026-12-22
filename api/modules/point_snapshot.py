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

A selected glider deployment, Argo float or ship cast replaces the sensor and
the bin: its own readings at one profile and depth, against the model output
nearest that profile's time (else that day's mean), at its place.

Values are in canonical units (variable_config.yml `unit`); the frontend
converts for display.
"""
from __future__ import annotations

import json
import math
from datetime import datetime, timedelta
from typing import Optional

import numpy as np

from modules.clickhouse_helpers import get_ch_client
from modules.extractTimeseries import (
    ALLOWED_VARIABLES,
    BOTTOM_DEPTH,
    DAILY_TABLE_BY_SOURCE,
    DATA_TABLE_BY_SOURCE,
    GRID_TABLE_BY_SOURCE,
    SOURCES,
    OutsideDomainError,
    _find_nearest_grid_point,
    _get_depth_levels,
    _resolve_depth,
)
from modules.extractSensorTimeseries import extract_sensor_timeseries, id_filter
from modules.extract_image import _time_param_for, resolve_bin_mode
from modules.gliders import argo_profiles_sql, is_argo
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


# At rest, a profile that starts just below (or ends just above) the depth asked for still answers.
EDGE_TOLERANCE_M = 5.0


def _reading_at(depths: list[float], values: list[float], depth: float,
                span: Optional[float], fill: bool) -> Optional[float]:
    """One variable of a profile (depths ascending) at `depth`: the mean of the
    readings within `span` (a section row), else, with `fill`, interpolated
    between the readings around it. Without `span`, the end reading counts for
    a depth just past it."""
    if span:
        hit = [v for d, v in zip(depths, values) if depth - span / 2 <= d < depth + span / 2]
        if hit:
            return sum(hit) / len(hit)
    if not fill:
        return None
    if depths[0] <= depth <= depths[-1]:
        return float(np.interp(depth, depths, values))
    end = 0 if depth < depths[0] else -1
    if span is None and abs(depths[end] - depth) <= max(EDGE_TOLERANCE_M, 0.1 * depth):
        return values[end]
    return None


def _last_profile(client, glider_id: str, t: datetime) -> tuple[int, datetime, float, float]:
    """(profile, time, lat, lon) of the deployment's latest profile at or before `t`."""
    table = argo_profiles_sql("[{d:String}]") if is_argo(glider_id) else "glider_profiles"
    rows = client.query(
        f"SELECT profile, time, latitude, longitude FROM {table} "
        "WHERE deployment_id = {d:String} AND time <= {t:DateTime} ORDER BY time DESC, profile DESC LIMIT 1",
        parameters={"d": glider_id, "t": t},
    ).result_rows
    if not rows:
        raise ValueError(f"No profile of {glider_id} by {t}")
    p, when, lat, lon = rows[0]
    return int(p), when, float(lat), float(lon)


def _seafloor(client, source: str, lat: float, lon: float) -> Optional[float]:
    """The nearest cell's seafloor depth, for a grid that stores it (`h`, LiveOcean's)."""
    table = GRID_TABLE_BY_SOURCE[source]
    if not client.query("SELECT count() FROM system.columns WHERE database = currentDatabase() "
                        "AND table = {t:String} AND name = 'h'", parameters={"t": table}).result_rows[0][0]:
        return None
    gx, gy, *_ = _find_nearest_grid_point(client, table, lat, lon, source=source)
    return float(client.query(f"SELECT h FROM {table} WHERE gridX = {{x:UInt16}} AND gridY = {{y:UInt16}} LIMIT 1",
                              parameters={"x": gx, "y": gy}).result_rows[0][0])


def _model_between_levels(client, source: str, lat: float, lon: float, depth: float,
                          mode: str, start: datetime, end: datetime) -> dict:
    """`_model_snapshot` at a depth that is no model level: interpolated between
    the levels around it, or down to the seafloor's row where the grid knows its
    depth, as the glider section's model is (gliders._levels_to_rows).
    LiveOcean's levels are hundreds of metres apart at depth."""
    def read(at: float) -> dict:
        return _model_snapshot(client, source, lat, lon, at, mode, start, end)

    levels = _get_depth_levels(client, DAILY_TABLE_BY_SOURCE[source])
    above = max((lv for lv in levels if lv <= depth), default=levels[0])
    out = read(above)
    if depth <= above:
        return out
    top, below = out["values"], next((lv for lv in levels if lv > depth), None)
    bottom = read(below)["values"] if below is not None else {}
    if all(bottom.get(v) is None for v in top):
        below = _seafloor(client, source, lat, lon)
        bottom = read(BOTTOM_DEPTH)["values"] if below is not None and below >= depth else {}
    f = (depth - above) / (below - above) if bottom else 0.0
    out["depth"] = depth
    out["values"] = {v: None if a is None or bottom.get(v) is None else a + (bottom[v] - a) * f
                     for v, a in top.items()}
    return out


def _platform_snapshot(client, depth: float, *, glider_id: Optional[str], profiles: Optional[tuple[int, int]],
                       cast_id: Optional[str], span: Optional[float]) -> dict:
    """The sensor half for a deployment's profiles (first, last) or a cast.
    Without `span` a depth outside the profile moves to its nearest end; the
    depth read is returned."""
    if cast_id:
        rows = client.query(
            "SELECT variable, depth, value FROM ship_cast_values WHERE cast_id = {c:String} "
            "AND isFinite(value) ORDER BY variable, depth", parameters={"c": cast_id}).result_rows
    else:
        table = argo_profiles_sql("[{d:String}]") if is_argo(glider_id) else "glider_profiles"
        rows = client.query(
            f"SELECT variable, depth, value FROM {table} WHERE deployment_id = {{d:String}} "
            "AND profile BETWEEN {p0:UInt32} AND {p1:UInt32} AND isFinite(value) ORDER BY variable, depth",
            parameters={"d": glider_id, "p0": profiles[0], "p1": profiles[1]}).result_rows
    series: dict[str, tuple[list, list]] = {}
    for var, d, v in rows:
        ds, vs = series.setdefault(var, ([], []))
        ds.append(float(d))
        vs.append(float(v))
    if span is None and series:
        top, bottom = min(d[0] for d, _ in series.values()), max(d[-1] for d, _ in series.values())
        # -1 is the model's bottom row: the deepest reading.
        depth = bottom if depth < 0 else min(max(depth, top), bottom)
    # A glider section leaves its gaps empty; Argo's, sampled up to 50 m apart, are filled in.
    fill = span is None or bool(glider_id and is_argo(glider_id))
    return {"id": cast_id or glider_id, "depth": depth,
            "variables": {var: _reading_at(d, v, depth, span, fill) for var, (d, v) in series.items()}}


def extract_point_snapshot(
    *,
    source: str,
    lat: float,
    lon: float,
    depth: float,
    dt: str,
    sensor_id: Optional[str] = None,
    sensor_depth: Optional[float] = None,
    glider_id: Optional[str] = None,
    profiles: Optional[tuple[int, int]] = None,
    cast_id: Optional[str] = None,
    depth_span: Optional[float] = None,
) -> dict:
    """Snapshot of every variable at (lat, lon) for the bin `dt` names.

    With `glider_id` or `cast_id`, `dt` is an instant and ``sensor`` holds that
    platform's readings at `depth` (averaged over `depth_span` metres, a section
    row, when given). `profiles` is the deployment's (first, last) profile;
    without it, the latest by `dt` is read, at its own time and place.

    Returns ``{"dt", "binMode", "model", "modelError", "sensor"}``. ``model``
    is None (with ``modelError`` set to OutsideDomainError's payload) when the
    point is outside the model domain — the sensor half still answers.
    """
    if source not in SOURCES:
        raise ValueError(f"Unknown source '{source}'")
    mode, start, end = _bin_window(source, dt)

    client = get_ch_client()
    try:
        model, model_error, platform = None, None, None
        if glider_id or cast_id:
            if mode != "hourly":
                raise ValueError("A glider, float or cast needs an instant")
            if glider_id and not profiles:
                p, when, lat, lon = _last_profile(client, glider_id, _time_param_for(mode, dt))
                profiles, dt = (p, p), when.strftime("%Y-%m-%dT%H%M%S")
                mode, start, end = _bin_window(source, dt)
            platform = _platform_snapshot(client, depth, glider_id=glider_id, profiles=profiles,
                                          cast_id=cast_id, span=depth_span)
            depth = platform["depth"]
        read_model = _model_between_levels if platform else _model_snapshot
        try:
            model = read_model(client, source, lat, lon, depth, mode, start, end)
            if platform and all(v is None for v in model["values"].values()):
                # Older than the hourly table (or a missing step): the day's mean.
                mode, start, end = _bin_window(source, dt[:10])
                model = read_model(client, source, lat, lon, depth, mode, start, end)
        except OutsideDomainError as exc:
            model_error = exc.to_payload()
        sensor = platform or (_sensor_snapshot(client, source, sensor_id, sensor_depth, depth, start, end)
                              if sensor_id else None)
        return {"dt": dt, "binMode": mode, "model": model, "modelError": model_error, "sensor": sensor}
    finally:
        client.close()
