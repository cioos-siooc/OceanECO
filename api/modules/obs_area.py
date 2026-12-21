"""Every observation of one variable inside a 4D box: a circle on the map, a
depth range, and the observation period (front/app/utils/obsFilter.ts). A
named area (front/app/config/areaPresets.ts) also sends its outline as
`polygon`, which narrows the circle that encloses it.

It reads only the sources the map is showing, as the frontend lists them:
the visible sensors (moorings, ONC sites; a display-time merge arrives as its
members' ids), the visible glider deployments and Argo floats, and the ship casts when their
layer is on. Nothing else in the box is read.

A platform is one sensor, one glider deployment, or one cast. Sensor and
glider rows are binned per platform in ClickHouse (mean, min, max, count and
mean depth per time bin), so an hourly mooring over decades stays a few
thousand points; a cast is one point, its values in the depth range averaged.
In the Depth view every cast is read, averaged per kind (CTD, bottle), time
bin and depth band, so casts widen with the bins like the rest.
The frontend plots these points as they are, or averages them across
platforms per bin (each platform once, so an hourly mooring doesn't drown a
monthly cast). `band` gives, per bin, the 10th–90th percentiles of every raw
value in it, pooled across platforms, for that Mean line's band.

Depth: a fixed-depth sensor's rows are stored at depth 0, so its catalog depth
is what the depth range tests; a profiler's (depth -1) and a glider's or
cast's rows carry their own.

Model at the observations: when the source (SalishSeaCast by default) models the variable and has
cells in the circle, each point also carries `model`, the model sampled where
and when that point's observations were taken, not over the whole box. Rows
are read per model depth level and (for a bin wider than a day) per day, each
matched to the nearest grid cell's value at that level and hour (else that
day's mean), then averaged with the observation counts as weights. A point
with no model match (outside the domain or its time, below the seafloor) has
null.
"""
from __future__ import annotations

import math
import uuid
from datetime import datetime, timedelta, timezone
from typing import Optional

import numpy as np

import shared.grid_lookup as grid_lookup
from clickhouse_connect.driver.external import ExternalData

from modules.clickhouse_helpers import get_ch_client
from modules.extractTimeseries import (
    DAILY_TABLE_BY_SOURCE, DATA_TABLE_BY_SOURCE, GRID_TABLE_BY_SOURCE, SOURCES, _get_depth_levels,
)
from modules.gliders import argo_profiles_sql, is_argo
from modules.ship_casts import VISIBLE_CASTS, _iso, cast_filter_sql, daylight_sql, variable_meta
from modules.hidden import visible_sql

MAX_RADIUS_KM = 200
# The largest protected area (front/public/layers/protected_areas.geojson) has ~2,900.
MAX_POLYGON_VERTICES = 5000
# Past this many points the bins widen (day → week → month → year).
MAX_POINTS = 20_000
# A box this short or shorter in time is binned hourly instead of daily.
HOURLY_SPAN = timedelta(days=21)
# Casts beyond this many keep the latest.
MAX_CASTS = 5_000
# The Depth view's depth bins (m): rows are grouped at the nearest, finer near
# the surface; each point still sits at its rows' mean depth.
DEPTH_BINS = [*range(0, 10), *range(10, 30, 2), *range(30, 100, 5), *range(100, 300, 10),
              *range(300, 1000, 50), *range(1000, 6001, 250)]
# Glider fixes per deployment returned for the Area tab's 3D view.
GLIDER_SAMPLES = 400
# An observation farther than this (lon/lat degrees) from every grid cell
# centre has no model match: ~1 km on SalishSeaCast's ~0.005° grid, ~2 km on
# LiveOcean's, whose cells widen to ~3 km offshore.
MODEL_MAX_DEG = {"SalishSeaCast": 0.012, "LiveOcean": 0.03}
# Per sampling unit: the model table, its value column and its time as a bin
# start (SalishSeaCast's hourly values sit at :30; LiveOcean's are 4-hourly,
# so only on-the-hour bins at its steps match and the rest take the day).
_MODEL = {
    "hour": (DATA_TABLE_BY_SOURCE, "{v}", "toStartOfHour(time)", "DateTime"),
    "day": (DAILY_TABLE_BY_SOURCE, "{v}_mean", "time", "Date"),
}

BINS = ("hour", "day", "week", "month", "year")
# Week, month and year starts are Dates in ClickHouse; toDateTime64 keeps every
# bin a datetime, so they sort alongside casts' times.
_BIN_SQL = {
    "hour": "toStartOfHour({t})",
    "day": "toStartOfDay({t})",
    "week": "toDateTime64(toStartOfWeek({t}, 1), 0)",  # weeks start on Monday
    "month": "toDateTime64(toStartOfMonth({t}), 0)",
    "year": "toDateTime64(toStartOfYear({t}), 0)",
}
# Casts go back to 1930: without this, bins of DateTime64 times before 1970 wrap.
_BIN_SETTINGS = {"enable_extended_results_for_datetime_functions": 1}


def _bin_start(dt: datetime, unit: Optional[str]) -> datetime:
    """Start of `dt`'s bin, matching _BIN_SQL; None leaves it as is."""
    if unit is None:
        return dt
    if unit == "hour":
        return dt.replace(minute=0, second=0, microsecond=0)
    day = dt.replace(hour=0, minute=0, second=0, microsecond=0)
    if unit == "day":
        return day
    if unit == "week":
        return day - timedelta(days=day.weekday())
    if unit == "month":
        return day.replace(day=1)
    return day.replace(month=1, day=1)


def _rebin(rows: list[tuple], unit: Optional[str]) -> list[tuple]:
    """Re-aggregate (platform, bin, mean, min, max, n, depth, model[, level])
    rows into wider bins (None: merge rows of the same bin); a row's optional
    level keeps it apart from its other levels'. The model is weighted by the
    counts of the rows that have one."""
    acc: dict[tuple, list] = {}
    for p, b, mean, lo, hi, n, depth, model, *level in rows:
        k = (p, _bin_start(b, unit), *level)
        a = acc.setdefault(k, [0.0, lo, hi, 0, 0.0, 0.0, 0])
        a[0] += mean * n
        a[1] = min(a[1], lo)
        a[2] = max(a[2], hi)
        a[3] += n
        a[4] += depth * n
        if model is not None:
            a[5] += model * n
            a[6] += n
    return [(p, b, s / n, lo, hi, n, d / n, ms / mn if mn else None)
            for (p, b, *_), (s, lo, hi, n, d, ms, mn) in acc.items()]


def _is_uuid(value: str) -> bool:
    try:
        uuid.UUID(str(value))
        return True
    except ValueError:
        return False


def check_polygon(polygon) -> list[list[list[tuple[float, float]]]] | None:
    """An area's outline as MultiPolygon coordinates ((lon, lat) rings, each
    polygon's first ring its outline and the rest its holes), or None. Takes one
    bare ring too. Raises ValueError when malformed."""
    if polygon is None:
        return None
    try:
        # A bare ring's first vertex is a number pair, a MultiPolygon's is nested two deeper.
        polys = [[polygon]] if isinstance(polygon[0][0], (int, float)) else polygon
        mp = [[[(float(lon), float(lat)) for lon, lat in ring] for ring in poly] for poly in polys]
    except (TypeError, ValueError, IndexError):
        raise ValueError("polygon must be a ring or MultiPolygon coordinates of (lon, lat) pairs")
    rings = [r for poly in mp for r in poly]
    if not mp or not all(mp) or not all(len(r) >= 3 for r in rings):
        raise ValueError("every polygon ring needs at least 3 vertices")
    if sum(map(len, rings)) > MAX_POLYGON_VERTICES:
        raise ValueError(f"polygon may have at most {MAX_POLYGON_VERTICES} vertices")
    # Written so NaN fails too.
    if not all(-180 <= lon <= 180 and -90 <= lat <= 90 for r in rings for lon, lat in r):
        raise ValueError("polygon vertex out of range")
    return mp


def in_polygon(lon: np.ndarray, lat: np.ndarray, mp: list[list[list[tuple[float, float]]]]) -> np.ndarray:
    """Even-odd test of each (lon, lat) against every ring of `mp`: for a valid
    MultiPolygon (holes inside their outline), as ClickHouse's pointInPolygon."""
    inside = np.zeros(np.shape(lon), bool)
    for ring in (r for poly in mp for r in poly):
        for (x0, y0), (x1, y1) in zip(ring, ring[1:] + ring[:1]):
            crosses = (y0 > lat) != (y1 > lat)
            with np.errstate(divide="ignore", invalid="ignore"):
                x = x0 + (lat - y0) * (x1 - x0) / (y1 - y0)
            inside ^= crosses & (lon < x)
    return inside


def _circle_sql(lat_col: str, lon_col: str, base: dict) -> str:
    """Inside the circle and, when the box has one, its polygon."""
    sql = f"greatCircleDistance({lon_col}, {lat_col}, {{lon:Float64}}, {{lat:Float64}}) <= {{r:Float64}}"
    if base.get("poly"):
        sql += f" AND pointInPolygon(({lon_col}, {lat_col}), {{poly:MultiPolygon}})"
    return sql


def _period_sql(column: str, period: dict) -> tuple[str, dict]:
    return cast_filter_sql(period.get("from"), period.get("to"), period.get("months"),
                           period.get("doy"), period.get("half"), column=column)


def _level_sql(depth: str) -> str:
    """The model depth level nearest `depth`, or NULL when there's no model."""
    lv = "{lv:Array(Float32)}"
    return f"if(empty({lv}), NULL, arrayReduce('argMin', {lv}, arrayMap(l -> abs(l - toFloat32({depth})), {lv})))"


def _diel_sql(diel: str, time: str, lat: str, lon: str) -> str:
    if diel == "day":
        return f" AND {daylight_sql(time, lat, lon)}"
    if diel == "night":
        return f" AND NOT {daylight_sql(time, lat, lon)}"
    return ""


def _sensor_rows(client, ids: list[str], base: dict, period: dict, diel: str, unit: str, band: list):
    """(platforms, rows) for the listed sensors inside the circle; rows are
    (platform, bin, mean, min, max, n, depth, lat, lon, model level). Appends
    to `band` a (FROM … WHERE …, params) source of their raw rows."""
    if not ids:
        return [], []
    found = client.query(
        "SELECT toString(id), name, latitude, longitude, depth, organization, "
        f"greatCircleDistance(longitude, latitude, {{lon:Float64}}, {{lat:Float64}}) "
        f"FROM sensors FINAL WHERE id IN {{ids:Array(UUID)}} AND {_circle_sql('latitude', 'longitude', base)}",
        parameters={**base, "ids": ids},
    ).result_rows
    if not found:
        return [], []
    sid = [r[0] for r in found]
    lats = [float(r[2]) for r in found]
    lons = [float(r[3]) for r in found]
    depths = [float(r[4]) for r in found]
    # Per-row position and depth without a join: each sensor's own, by id.
    lat_e = "transform(toString(sensor_id), {sid:Array(String)}, {slat:Array(Float64)}, 0.)"
    lon_e = "transform(toString(sensor_id), {sid:Array(String)}, {slon:Array(Float64)}, 0.)"
    cat_depth = "transform(toString(sensor_id), {sid:Array(String)}, {sdep:Array(Float64)}, -1.)"
    depth_e = f"if({cat_depth} = -1, toFloat64(depth), {cat_depth})"
    period_where, period_params = _period_sql("time", period)
    src = ("FROM sensor_timeseries FINAL "
           "WHERE sensor_id IN {sidu:Array(UUID)} AND variable = {v:String} AND NOT isNaN(value) "
           f"AND {depth_e} BETWEEN {{d0:Float64}} AND {{d1:Float64}} AND {period_where}"
           f"{_diel_sql(diel, 'time', lat_e, lon_e)}")
    params = {**base, **period_params, "sid": sid, "sidu": sid, "slat": lats, "slon": lons, "sdep": depths}
    rows = client.query(
        f"SELECT toString(sensor_id), {_BIN_SQL[unit].format(t='time')} AS b, "
        f"avg(value), min(value), max(value), count(), avg({depth_e}), {_level_sql(depth_e)} AS lv "
        f"{src} GROUP BY sensor_id, b, lv",
        parameters=params, settings=_BIN_SETTINGS,
    ).result_rows
    band.append((src, params))
    pos = {r[0]: (float(r[2]), float(r[3])) for r in found}
    rows = [tuple(r[:7]) + pos[r[0]] + (r[7],) for r in rows]
    present = {r[0] for r in rows}
    platforms = [{
        "id": r[0], "type": "sensor", "name": r[1], "lat": float(r[2]), "lon": float(r[3]),
        "depth": None if float(r[4]) == -1 else float(r[4]), "organization": r[5],
        "distanceKm": round(float(r[6]) / 1000, 2),
    } for r in found if r[0] in present]
    return platforms, rows


def _moving_tables(ids: list[str]) -> list[tuple[str, str]]:
    """(table, type) per kind of moving platform in `ids`: glider deployments
    or Argo floats, both in glider_profiles' columns, for the {g:Array(String)}
    parameter."""
    out = []
    if any(not is_argo(i) for i in ids):
        out.append(("glider_profiles", "glider"))
    if any(is_argo(i) for i in ids):
        out.append((argo_profiles_sql("{g:Array(String)}"), "argo"))
    return out


def _glider_rows(client, ids: list[str], base: dict, period: dict, diel: str, unit: str, band: list):
    """(platforms, rows) for the listed glider deployments' and Argo floats'
    fixes inside the circle; rows and `band` as _sensor_rows'."""
    if not ids:
        return [], []
    # Deployments whose bounding box can reach the circle; the rows' own fixes
    # decide. Argo floats skip this: their profile table is small.
    dlat = base["r"] / 111_320
    dlon = dlat / max(math.cos(math.radians(base["lat"])), 0.01)
    gliders = [i for i in ids if not is_argo(i)]
    near = [r[0] for r in client.query(
        "SELECT deployment_id FROM glider_deployments FINAL WHERE deployment_id IN {ids:Array(String)} "
        f"AND {visible_sql('glider', 'deployment_id')} "
        "AND lat_max >= {la0:Float64} AND lat_min <= {la1:Float64} AND lon_max >= {lo0:Float64} AND lon_min <= {lo1:Float64}",
        parameters={"ids": gliders, "la0": base["lat"] - dlat, "la1": base["lat"] + dlat,
                    "lo0": base["lon"] - dlon, "lo1": base["lon"] + dlon},
    ).result_rows] if gliders else []
    near += [i for i in ids if is_argo(i)]
    if not near:
        return [], []
    period_where, period_params = _period_sql("time", period)
    platforms, rows = [], []
    for table, kind in _moving_tables(near):
        # Its own id parameter, so gliders' and floats' sources can share the band's query.
        g = f"g_{kind}"
        src = (f"FROM {table.replace('{g:', '{' + g + ':')} "
               f"WHERE deployment_id IN {{{g}:Array(String)}} AND variable = {{v:String}} AND NOT isNaN(value) "
               f"AND depth BETWEEN {{d0:Float64}} AND {{d1:Float64}} AND {_circle_sql('latitude', 'longitude', base)} "
               f"AND {period_where}{_diel_sql(diel, 'time', 'latitude', 'longitude')}")
        params = {**base, **period_params, g: [i for i in near if is_argo(i) == (kind == "argo")]}
        found = client.query(
            f"SELECT deployment_id, {_BIN_SQL[unit].format(t='time')} AS b, "
            "avg(value), min(value), max(value), count(), avg(depth), avg(latitude), avg(longitude), "
            f"{_level_sql('depth')} AS lv {src} GROUP BY deployment_id, b, lv",
            parameters=params, settings=_BIN_SETTINGS,
        ).result_rows
        band.append((src, params))
        present = {r[0] for r in found}
        platforms += [{"id": g, "type": kind, "name": g} for g in near if g in present]
        rows += found
    return platforms, rows


def _glider_samples(client, platforms: list[dict], base: dict, period: dict, diel: str) -> None:
    """Give each glider platform `samples`: up to GLIDER_SAMPLES of its
    (lon, lat, depth) fixes in the box, for plotting where it went."""
    if not platforms:
        return
    period_where, period_params = _period_sql("time", period)
    ids = [p["id"] for p in platforms]
    found = {}
    for table, kind in _moving_tables(ids):
        found.update(client.query(
            "SELECT deployment_id, groupArraySample({k:UInt32}, 1)((longitude, latitude, depth)) "
            f"FROM {table} "
            "WHERE deployment_id IN {g:Array(String)} AND variable = {v:String} AND NOT isNaN(value) "
            f"AND depth BETWEEN {{d0:Float64}} AND {{d1:Float64}} AND {_circle_sql('latitude', 'longitude', base)} "
            f"AND {period_where}{_diel_sql(diel, 'time', 'latitude', 'longitude')} "
            "GROUP BY deployment_id",
            parameters={**base, **period_params, "g": [i for i in ids if is_argo(i) == (kind == "argo")], "k": GLIDER_SAMPLES},
        ).result_rows)
    for p in platforms:
        p["samples"] = [[round(float(lo), 5), round(float(la), 5), round(float(d), 1)] for lo, la, d in found.get(p["id"], [])]


def _cast_bins(client, base: dict, period: dict, diel: str, unit: str):
    """(platforms, rows, total) for the Depth view: every cast in the circle,
    averaged per kind, time bin and depth band; rows as _sensor_rows'."""
    period_where, period_params = _period_sql("time", period)
    where = (f"{_circle_sql('latitude', 'longitude', base)} AND has(variables, {{v:String}}) AND {period_where}"
             f" AND {VISIBLE_CASTS}{_diel_sql(diel, 'time', 'latitude', 'longitude')}")
    params = {**base, **period_params}
    rows = client.query(
        f"SELECT concat('casts-', ck), {_BIN_SQL[unit].format(t='ct')} AS b, "
        f"avg(value), min(value), max(value), count(), avg(depth), avg(cla), avg(clo), {_level_sql('depth')} AS lv "
        "FROM ship_cast_values INNER JOIN (SELECT cast_id, kind AS ck, time AS ct, latitude AS cla, longitude AS clo "
        f"FROM ship_casts FINAL WHERE {where}) AS c USING cast_id "
        "WHERE variable = {v:String} AND NOT isNaN(value) AND depth BETWEEN {d0:Float64} AND {d1:Float64} "
        "GROUP BY ck, b, lv",
        parameters=params, settings=_BIN_SETTINGS,
    ).result_rows
    if not rows:
        return [], [], 0
    total = client.query(f"SELECT count() FROM ship_casts FINAL WHERE {where}", parameters=params).first_row[0]
    kinds = sorted({r[0] for r in rows})
    return [{"id": k, "type": k.removeprefix("casts-"), "name": k} for k in kinds], rows, int(total)


def _cast_points(client, base: dict, period: dict, diel: str, band: list):
    """(platforms, rows, truncated, total) for casts inside the circle: rows
    as _sensor_rows', one per cast and model level, its values in the depth
    range averaged; `band` as _sensor_rows', each value at its cast's time."""
    period_where, period_params = _period_sql("time", period)
    where = (f"{_circle_sql('latitude', 'longitude', base)} AND has(variables, {{v:String}}) AND {period_where}"
             f" AND {VISIBLE_CASTS}{_diel_sql(diel, 'time', 'latitude', 'longitude')}")
    params = {**base, **period_params}
    casts = client.query(
        "SELECT cast_id, kind, time, latitude, longitude, mission_id, "
        "greatCircleDistance(longitude, latitude, {lon:Float64}, {lat:Float64}) "
        f"FROM ship_casts FINAL WHERE {where} ORDER BY time DESC, cast_id LIMIT {{n:UInt32}}",
        parameters={**params, "n": MAX_CASTS + 1},
    ).result_rows
    truncated = len(casts) > MAX_CASTS
    total = (client.query(f"SELECT count() FROM ship_casts FINAL WHERE {where}", parameters=params).first_row[0]
             if truncated else len(casts))
    casts = casts[:MAX_CASTS]
    if not casts:
        return [], [], False, 0
    by_id = {c[0]: c for c in casts}
    # The same casts picked again in ClickHouse: 5,000 ids as an Array param
    # overflow its 128 KiB http_max_field_value_size.
    picked = (f"SELECT cast_id FROM ship_casts FINAL WHERE {where} "
              "ORDER BY time DESC, cast_id LIMIT {nc:UInt32}")
    where = (f"WHERE cast_id IN ({picked}) AND variable = {{v:String}} AND NOT isNaN(value) "
             "AND depth BETWEEN {d0:Float64} AND {d1:Float64}")
    params = {**params, "nc": len(casts)}
    rows = client.query(
        f"SELECT cast_id, avg(value), min(value), max(value), count(), avg(depth), {_level_sql('depth')} AS lv "
        f"FROM ship_cast_values {where} GROUP BY cast_id, lv",
        parameters=params,
    ).result_rows
    band.append(("FROM ship_cast_values INNER JOIN (SELECT cast_id, time FROM ship_casts FINAL "
                 f"WHERE cast_id IN ({picked})) AS c USING cast_id {where}", params))
    out = []
    for cid, mean, lo, hi, n, depth, lv in rows:
        c = by_id[cid]
        out.append((cid, c[2], mean, lo, hi, n, depth, float(c[3]), float(c[4]), lv))
    present = {r[0] for r in out}
    platforms = [{
        "id": c[0], "type": c[1], "name": c[5] or c[0], "lat": float(c[3]), "lon": float(c[4]),
        "distanceKm": round(float(c[6]) / 1000, 2),
    } for c in casts if c[0] in present]
    # Untruncated, count only casts with a value in the depth range.
    return platforms, out, truncated, int(total) if truncated else len(platforms)


def _band(client, sources: list[tuple[str, dict]], unit: str) -> dict:
    """Per bin, for `unit` and every wider bin: the 10th and 90th percentiles
    of every raw value in the sources (sensors, gliders, floats, cast samples
    pooled, so a frequent sampler weighs more) and their count. Computed for
    every width because percentiles can't be merged into wider bins later."""
    if not sources:
        return {}
    units = BINS[BINS.index(unit):]
    rows_sql = " UNION ALL ".join(f"SELECT toDateTime64(time, 0) AS t, value {src}" for src, _ in sources)
    ub = ", ".join(f"('{u}', {_BIN_SQL[u].format(t='t')})" for u in units)
    params = {k: v for _, p in sources for k, v in p.items()}
    found = client.query(
        f"SELECT ub.1 AS u, ub.2 AS b, quantiles(0.1, 0.9)(value), count() FROM ({rows_sql}) "
        f"ARRAY JOIN [{ub}] AS ub GROUP BY u, b ORDER BY u, b",
        parameters=params, settings=_BIN_SETTINGS,
    ).result_rows
    out = {u: {"time": [], "p10": [], "p90": [], "n": []} for u in units}
    for u, b, (p10, p90), n in found:
        o = out[u]
        o["time"].append(_iso(b))
        o["p10"].append(float(p10))
        o["p90"].append(float(p90))
        o["n"].append(int(n))
    return out


def _model_levels(client, source: str, variable: str, base: dict) -> list[float]:
    """The model's depth levels when it models `variable` and has cells in
    the circle; else empty, and no model is sampled."""
    if variable not in SOURCES[source]["variables"]:
        return []
    tree, _, _ = grid_lookup._build_kdtree(GRID_TABLE_BY_SOURCE[source])
    dist, _ = tree.query([base["lon"], base["lat"]])
    # In longitude degrees, the wider: a superset of the circle.
    reach = base["r"] / 111_320 / max(math.cos(math.radians(base["lat"])), 0.01)
    if dist > reach + MODEL_MAX_DEG[source]:
        return []
    return _get_depth_levels(client, DAILY_TABLE_BY_SOURCE[source])


def _model_values(client, source: str, variable: str, unit: str, rows: list[tuple]) -> list[Optional[float]]:
    """The model at each (platform, bin, …, lat, lon, level) row: the nearest
    cell's value at that level, for the row's hour when `unit` is hour and the
    hourly table has it, else for its day."""
    out: list[Optional[float]] = [None] * len(rows)
    keep = [i for i, r in enumerate(rows) if r[9] is not None]
    if not keep:
        return out
    tree, gx, gy = grid_lookup._build_kdtree(GRID_TABLE_BY_SOURCE[source])
    dist, idx = tree.query(np.array([(rows[i][8], rows[i][7]) for i in keep]))
    cells = {i: (int(gx[j]), int(gy[j])) for i, d, j in zip(keep, dist, idx) if d <= MODEL_MAX_DEG[source]}
    for u in ("hour", "day") if unit == "hour" else ("day",):
        tables, col, t_sql, t_type = _MODEL[u]
        table, col = tables[source], col.format(v=variable)
        want: dict[tuple, list[int]] = {}
        for i, (x, y) in cells.items():
            if out[i] is None:
                t = _bin_start(rows[i][1], u)
                want.setdefault((x, y, float(rows[i][9]), t if u == "hour" else t.date()), []).append(i)
        if not want:
            continue
        times = [k[3] for k in want]
        # The keys go as an external table: a decade of a mooring's days is too
        # long for a query parameter.
        keys = ExternalData(
            file_name="keys", fmt="TabSeparated",
            structure=["x UInt16", "y UInt16", "d Float32", f"t {t_type}"],
            data="".join(f"{x}\t{y}\t{d!r}\t{t:%Y-%m-%d %H:%M:%S}\n" if u == "hour" else f"{x}\t{y}\t{d!r}\t{t}\n"
                         for x, y, d, t in want).encode(),
        )
        found = client.query(
            f"SELECT gridX, gridY, depth, {t_sql} AS t, avg({col}) FROM {table} "
            "WHERE gridX IN (SELECT x FROM keys) AND gridY IN (SELECT y FROM keys) "
            f"AND time BETWEEN {{t0:{t_type}}} AND {{t1:{t_type}}} + {3600 if u == 'hour' else 1} "
            "AND (gridX, gridY, depth, t) IN (SELECT x, y, d, t FROM keys) "
            f"AND NOT isNaN({col}) GROUP BY gridX, gridY, depth, t",
            parameters={"t0": min(times), "t1": max(times)}, external_data=keys,
        ).result_rows
        for x, y, d, t, value in found:
            for i in want.get((int(x), int(y), float(d), t), []):
                out[i] = float(value)
    return out


def obs_area(variable: str, lat: float, lon: float, radius_km: float,
             depth_min: float, depth_max: float, period: Optional[dict] = None,
             diel: str = "all", sensor_ids: Optional[list[str]] = None,
             glider_ids: Optional[list[str]] = None, casts: bool = False,
             bin: str = "auto", by_depth: bool = False, source: str = "SalishSeaCast",
             polygon: Optional[list] = None) -> dict:
    """Points of `variable` in the box from the listed sources; see the module
    docstring. `period` holds the obsFilter's resolved from/to/months/doy/half;
    `polygon` (check_polygon), inside the circle, narrows it.
    `by_depth` keeps each platform's depths apart (DEPTH_BINS), for plotting
    against depth, and samples no model."""
    if variable not in variable_meta():
        raise ValueError(f"Unknown variable {variable!r}")
    if source not in SOURCES:
        raise ValueError(f"Unknown source {source!r}")
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        raise ValueError("lat/lon out of range")
    if not 0 < radius_km <= MAX_RADIUS_KM:
        raise ValueError(f"radiusKm must be in (0, {MAX_RADIUS_KM}]")
    if depth_max < depth_min:
        raise ValueError("depthMax must not be above depthMin")
    if diel not in ("all", "day", "night"):
        raise ValueError("diel must be all, day or night")
    if bin != "auto" and bin not in BINS:
        raise ValueError(f"bin must be auto or one of {', '.join(BINS)}")
    ring = check_polygon(polygon)
    period = period or {}
    _period_sql("time", period)  # validate before querying
    sensor_ids = [i for i in (sensor_ids or []) if _is_uuid(i)]

    base = {"v": variable, "lat": float(lat), "lon": float(lon), "r": float(radius_km) * 1000,
            "d0": float(depth_min), "d1": float(depth_max)}
    if ring:
        base["poly"] = ring
    unit = "day" if bin == "auto" else bin
    client = get_ch_client()
    try:
        levels = _model_levels(client, source, variable, base) if (sensor_ids or glider_ids or casts) and not by_depth else []
        base["lv"] = [float(d) for d in DEPTH_BINS] if by_depth else levels

        band: list[tuple[str, dict]] = []

        def binned(u: str):
            # With a model, wider bins are read daily so it's sampled on the days observed.
            q = "day" if levels and u not in ("hour", "day") else u
            band.clear()
            s = _sensor_rows(client, sensor_ids or [], base, period, diel, q, band)
            g = _glider_rows(client, glider_ids or [], base, period, diel, q, band)
            k = _cast_bins(client, base, period, diel, q) if casts and by_depth else ([], [], 0)
            return s, g, k

        (sp, sr), (gp, gr), (kp, kr, kn) = binned(unit)
        if bin == "auto" and (sr or gr or kr):
            times = [r[1] for r in sr + gr + kr]
            if max(times) - min(times) <= HOURLY_SPAN:
                unit = "hour"
                (sp, sr), (gp, gr), (kp, kr, kn) = binned(unit)
        _glider_samples(client, gp, base, period, diel)
        cp, cr, casts_truncated, casts_total = (_cast_points(client, base, period, diel, band)
                                                 if casts and not by_depth else ([], [], False, kn))
        binned_rows = sr + gr + kr
        fine = binned_rows + cr
        model = _model_values(client, source, variable, unit, fine) if levels else [None] * len(fine)

        fine = [r[:7] + (m,) + ((r[9],) if by_depth else ()) for r, m in zip(fine, model)]
        rows = _rebin(fine[:len(binned_rows)], unit)
        cr = _rebin(fine[len(binned_rows):], None)
        if bin == "auto":
            for wider in BINS[BINS.index(unit) + 1:]:
                # Casts can't widen: binned rows keep at least half the budget.
                if len(rows) <= max(MAX_POINTS - len(cr), MAX_POINTS // 2):
                    break
                rows, unit = _rebin(rows, wider), wider
        # The Depth view has no band.
        bands = {} if by_depth else _band(client, band, unit)
    finally:
        client.close()

    platforms = sp + gp + kp + cp
    index = {p["id"]: i for i, p in enumerate(platforms)}
    points = sorted(rows + cr, key=lambda r: r[1])
    return {
        "variable": variable,
        "bin": unit,
        "platforms": platforms,
        "points": {
            "platform": [index[r[0]] for r in points],
            "time": [_iso(r[1]) for r in points],
            "value": [float(r[2]) for r in points],
            "min": [float(r[3]) for r in points],
            "max": [float(r[4]) for r in points],
            "n": [int(r[5]) for r in points],
            "depth": [round(float(r[6]), 1) for r in points],
            "model": [r[7] for r in points] if levels else None,
        },
        "band": bands,
        "castsTruncated": casts_truncated,
        "castsTotal": casts_total,
    }
