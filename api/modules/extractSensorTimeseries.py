"""extractSensorTimeseries.py

Read a sensor time series from ClickHouse sensor_timeseries.

The canonical variable name is stored directly as the `variable` column, so
no code-resolution step is needed — just query by (sensor_id, variable, time
range).  Depth selection (nearest) is handled in CH to avoid pulling all
depths over the wire.

Fixed-depth sensors (sensors.depth != -1) have one depth value recorded
across their whole history, so "nearest stored depth, then exact match"
degenerates to "the one depth". Variable-depth ("profiler") sensors
(sensors.depth == -1, e.g. a Wirewalker) cast continuously through the water
column — there is no single stored depth to match exactly, so a requested
depth is instead snapped to the nearest *model* depth level (via `source`)
and matched against a window around that level. See extract_depth_profile.py
for the sibling endpoint that bins a profiler's full water column at once;
this module only ever resolves to one target depth.

A sensor can have several instruments per variable (ONC sites with child
locations, e.g. CRIP.C1 and CRIP.C2), each stored as its own series under
sensor_timeseries.source. By default the series are merged: each timestamp
takes the value of the highest-priority instrument that has one, in the order
the sensor's catalog entry lists them (sensors.device_config.sources). Passing
`instrument` returns that one instrument's series instead.

A display-time merge of several fixed-depth sensors (redeployments of one
site, joined by front/app/utils/sensorMerge.ts under the user's distance and
depth tolerance) arrives as their ids joined by commas. It is read as one
sensor: every member's rows under the variable, averaged per timestamp where
deployments overlap, reported at the members' mean depth. Storage is never
merged; see `sensor_ids()`.

Returns a dict ready to serialize as a JSON response:
  {"time": [...], "value": [...]}
  {"time": [...], "depth": [...], "value": [...]}   — when depth data exists
"""

from __future__ import annotations

import json
import math
import re
from datetime import datetime, timezone
from typing import Optional

from modules.clickhouse_helpers import get_ch_client
from modules.extractTimeseries import DATA_TABLE_BY_SOURCE, _get_depth_levels, _nearest_level_index


def _fmt(dt_str: str) -> str:
    """Normalise an ISO-8601 string to the format ClickHouse DateTime accepts."""
    dt = datetime.fromisoformat(dt_str.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.strftime("%Y-%m-%d %H:%M:%S")


def sensor_ids(sensor_id) -> list[str]:
    """`sensor_id` as a list of ids: one sensor, or a display-time merge of
    several, which the frontend sends as their ids joined by commas. Each id
    is reduced to UUID characters, so the result is safe to quote into SQL."""
    ids = [re.sub(r"[^0-9A-Za-z-]", "", part) for part in str(sensor_id).split(",")]
    return [i for i in ids if i]


def id_filter(sensor_id, column: str = "sensor_id") -> str:
    """SQL matching `column` to the sensor, or to every member of a merge."""
    ids = sensor_ids(sensor_id)
    if len(ids) == 1:
        return f"{column} = '{ids[0]}'"
    quoted = ", ".join(f"'{i}'" for i in ids)
    return f"{column} IN ({quoted})"


def is_merged(sensor_id) -> bool:
    return len(sensor_ids(sensor_id)) > 1


def _is_profiler_sensor(client, sensor_id: str) -> bool:
    # A merge only ever joins fixed-depth sensors (sensorMerge.ts).
    if is_merged(sensor_id):
        return False
    rows = client.query(
        f"SELECT depth FROM sensors FINAL WHERE {id_filter(sensor_id, 'id')} LIMIT 1"
    ).result_rows
    return bool(rows) and float(rows[0][0]) == -1.0


def source_rank_sql(client, sensor_id: str, variable: str) -> str:
    """SQL ranking a row's `source` by the sensor's priority order for
    `variable`: 1 for the first instrument, and past the end for one no longer
    listed. Constant for single-source sensors (ERDDAP, most ONC), and for a
    merge, whose members' instrument lists don't share one order."""
    if is_merged(sensor_id):
        return "0"
    safe_id = sensor_ids(sensor_id)[0]
    rows = client.query(
        f"SELECT device_config FROM sensors FINAL WHERE id = '{safe_id}' LIMIT 1"
    ).result_rows
    config = json.loads(rows[0][0]) if rows and rows[0][0] else {}
    labels = [f"{s['locationCode']}/{s['deviceCategoryCode']}"
              for s in (config.get("sources") or {}).get(variable) or []]
    if len(labels) < 2:
        return "0"
    listed = ", ".join("'" + label.replace("'", "''") + "'" for label in labels)
    return f"if(indexOf([{listed}], source) = 0, {len(labels) + 1}, indexOf([{listed}], source))"


def series_query(client, sensor_id: str, variable: str, instrument: Optional[str],
                 where: str, keys: str, columns: str) -> str:
    """A sensor_timeseries read of `columns` (from `keys` plus `value`) under
    `where`: one row per `keys`, the highest-priority instrument's value — or
    only `instrument`'s rows when one is named, bound as `{inst:String}`, so
    the caller passes `parameters={"inst": instrument, ...}`."""
    if instrument is not None:
        return (f"SELECT {columns} FROM sensor_timeseries FINAL "
                f"WHERE {where} AND source = {{inst:String}} ORDER BY {keys}")
    rank = source_rank_sql(client, sensor_id, variable)
    return (f"SELECT {columns} FROM ("
            f"  SELECT {keys}, argMin(value, {rank}) AS value FROM sensor_timeseries FINAL "
            f"  WHERE {where} GROUP BY {keys}"
            f") ORDER BY {keys}")


def variable_span(sensor_id: str, variable: str) -> Optional[dict]:
    """First and last reading of `variable` at any depth or instrument, so an
    empty window can say where the data is: {"from": iso, "to": iso}, or None."""
    client = get_ch_client()
    try:
        rows = client.query(
            f"SELECT min(time), max(time), count() FROM sensor_timeseries "
            f"WHERE {id_filter(sensor_id)} AND variable = {{v:String}}",
            parameters={"v": variable},
        ).result_rows
    finally:
        client.close()
    if not rows or not rows[0][2]:
        return None
    return {"from": rows[0][0].strftime("%Y-%m-%dT%H:%M:%S"), "to": rows[0][1].strftime("%Y-%m-%dT%H:%M:%S")}


def _voronoi_window(idx: int, levels: list[float]) -> tuple[float, float]:
    """[lo, hi] band around levels[idx], bounded by midpoints to its neighbours."""
    lo = -float("inf") if idx == 0 else (levels[idx - 1] + levels[idx]) / 2
    hi = float("inf") if idx == len(levels) - 1 else (levels[idx] + levels[idx + 1]) / 2
    return lo, hi


def extract_sensor_timeseries(
    sensor_id: str,
    variable: str,
    from_date: str,
    to_date: str,
    depth: Optional[float] = None,
    source: Optional[str] = None,
    instrument: Optional[str] = None,
) -> dict:
    """
    Read sensor time series from ClickHouse.

    Parameters
    ----------
    sensor_id : integer sensor ID
    variable  : canonical variable name (e.g. "dissolved_oxygen")
    from_date : ISO-8601 string (start, inclusive)
    to_date   : ISO-8601 string (end, inclusive)
    depth     : optional depth in metres; if None, returns all depth levels
    source    : model source (e.g. "SalishSeaCast"); only used to resolve
                the model's depth levels for a variable-depth sensor's
                depth-window query — ignored for fixed-depth sensors
    instrument : one instrument's series (a sensor_timeseries.source value,
                 e.g. "CRIP.C1/CTD"); None merges them by priority

    Returns
    -------
    dict with keys:
      "time"  — list of ISO-8601 strings
      "value" — list of float | None
      "depth" — list of float  (present only when the data has a depth dimension)

    Raises
    ------
    FileNotFoundError — no data found for this sensor / variable
    ValueError — depth requested for a variable-depth sensor without a
                 recognized `source`
    """
    client = get_ch_client()

    from_str = _fmt(from_date)
    to_str   = _fmt(to_date)

    # Request strings are bound server-side, never pasted into the SQL.
    params = {"v": variable, **({"inst": instrument} if instrument is not None else {})}
    safe_id  = ",".join(sensor_ids(sensor_id))
    where_id = id_filter(sensor_id)

    if is_merged(sensor_id):
        return _merged_series(client, where_id, sensor_id, variable,
                              from_str, to_str, with_depth=depth is not None)

    if depth is not None and _is_profiler_sensor(client, sensor_id):
        if source not in DATA_TABLE_BY_SOURCE:
            raise ValueError(f"A recognized 'source' is required to query a variable-depth sensor by depth (got {source!r}).")
        levels = _get_depth_levels(client, DATA_TABLE_BY_SOURCE[source])
        if not levels:
            raise FileNotFoundError(f"No model depth levels found for source '{source}'.")
        level_idx = _nearest_level_index(float(depth), levels)
        target_level = levels[level_idx]
        lo, hi = _voronoi_window(level_idx, levels)

        result = client.query(series_query(
            client, safe_id, variable, instrument,
            f"{where_id} AND variable = {{v:String}} "
            f"AND depth >= {lo} AND depth < {hi} "
            f"AND time >= toDateTime('{from_str}') AND time <= toDateTime('{to_str}')",
            keys="time, depth", columns="time, value",
        ), parameters=params)
        rows = result.result_rows
        if not rows:
            return {"time": [], "value": [], "depth": target_level}

        times_out = [r[0].strftime("%Y-%m-%dT%H:%M:%S") for r in rows]
        values_out = [None if math.isnan(r[1]) else float(r[1]) for r in rows]
        return {"time": times_out, "depth": target_level, "value": values_out}

    if depth is not None:
        # Find the single stored depth closest to the requested value, then
        # fetch only rows at that depth.  Two queries, both tiny.
        instrument_where = " AND source = {inst:String}" if instrument else ""
        nearest_rows = client.query(
            f"SELECT depth FROM sensor_timeseries "
            f"WHERE {where_id} AND variable = {{v:String}}{instrument_where} "
            f"ORDER BY abs(depth - {float(depth)}) LIMIT 1",
            parameters=params,
        ).result_rows
        if not nearest_rows:
            raise FileNotFoundError(
                f"No data found for sensor {sensor_id}, variable '{variable}'"
            )
        target_depth = float(nearest_rows[0][0])

        result = client.query(series_query(
            client, safe_id, variable, instrument,
            f"{where_id} AND variable = {{v:String}} "
            f"AND depth = {target_depth} "
            f"AND time >= toDateTime('{from_str}') AND time <= toDateTime('{to_str}')",
            keys="time", columns="time, value",
        ), parameters=params)
        rows = result.result_rows
        if not rows:
            return {"time": [], "value": [], "depth": target_depth}

        times_out = [r[0].strftime("%Y-%m-%dT%H:%M:%S") for r in rows]
        values_out = [None if math.isnan(r[1]) else float(r[1]) for r in rows]
        return {"time": times_out, "depth": target_depth, "value": values_out}

    # No depth filter — return all depth levels.
    result = client.query(series_query(
        client, safe_id, variable, instrument,
        f"{where_id} AND variable = {{v:String}} "
        f"AND time >= toDateTime('{from_str}') AND time <= toDateTime('{to_str}')",
        keys="time, depth", columns="time, depth, value",
    ), parameters=params)
    rows = result.result_rows
    if not rows:
        raise FileNotFoundError(
            f"No data found for sensor {sensor_id}, variable '{variable}'"
        )

    # Check whether all rows share the same depth (fixed-depth sensor) or not.
    depths = [float(r[1]) for r in rows]
    all_same_depth = len(set(depths)) == 1

    times_out  = [r[0].strftime("%Y-%m-%dT%H:%M:%S") for r in rows]
    values_out = [None if math.isnan(float(r[2])) else float(r[2]) for r in rows]

    if all_same_depth:
        # Fixed-depth sensor — omit depth from response to match old NC behaviour.
        return {"time": times_out, "value": values_out}

    return {"time": times_out, "depth": depths, "value": values_out}


def _merged_series(client, where_id: str, sensor_id: str, variable: str,
                   from_str: str, to_str: str, with_depth: bool) -> dict:
    """A display-time merge's series: every member's rows, one value per
    timestamp (the mean where deployments overlap). With `with_depth` the
    response carries the members' mean depth, as a fixed sensor's carries its
    one stored depth."""
    rows = client.query(
        f"SELECT time, avg(value), avg(depth) FROM sensor_timeseries FINAL "
        f"WHERE {where_id} AND variable = {{v:String}} AND NOT isNaN(value) "
        f"AND time >= toDateTime('{from_str}') AND time <= toDateTime('{to_str}') "
        f"GROUP BY time ORDER BY time",
        parameters={"v": variable},
    ).result_rows
    if not rows:
        if with_depth:
            return {"time": [], "value": [], "depth": None}
        raise FileNotFoundError(f"No data found for sensor {sensor_id}, variable '{variable}'")
    out = {
        "time": [r[0].strftime("%Y-%m-%dT%H:%M:%S") for r in rows],
        "value": [float(r[1]) for r in rows],
    }
    if with_depth:
        out["depth"] = round(sum(float(r[2]) for r in rows) / len(rows), 1)
    return out
