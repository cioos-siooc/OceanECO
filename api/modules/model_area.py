"""The model averaged over the Area tab's box: a circle (narrowed by a named
area's `polygon`) and a depth range, one
value per day over the source's whole daily record, plus that series'
day-of-year climatology.

Independent of the observations: front/app/components/area/AreaPanel.vue
plots it beside them, while `obs_area` still samples the model at each
observation for a like-for-like comparison.

Cost: the daily table is sorted (gridX, gridY, time, depth), so a depth range
still reads every level of every cell it touches; a 50 km circle of every
cell took ~16 s. A wide circle is read on every Nth grid row and column
instead, keeping about TARGET_CELLS cells (~0.8 s at 200 km; at 50 km the
20-year mean moved by 0.001 °C).

Depth: each level weighs by the part of its layer (midpoints between level
centres) inside the range, so thin surface levels don't outweigh deep ones.
"""
from __future__ import annotations

import math
import numpy as np

import shared.grid_lookup as grid_lookup
from modules.clickhouse_helpers import get_ch_client
from modules.extractTimeseries import (
    BOTTOM_DEPTH, DAILY_TABLE_BY_SOURCE, GRID_TABLE_BY_SOURCE, SOURCES, _get_depth_levels, check_source_var,
)
from modules.obs_area import MAX_RADIUS_KM, check_polygon, in_polygon

TARGET_CELLS = 300
# As extract_climate_timeseries: the climatology covers whole years only.
CLIM_LAST_YEAR = 2025

# Water cells per daily table (the grid tables hold land too), read once per process.
_WATER: dict[str, set[tuple[int, int]]] = {}


def _water_cells(client, table: str) -> set[tuple[int, int]]:
    if table not in _WATER:
        rows = client.query(
            f"SELECT DISTINCT gridX, gridY FROM {table} "
            f"WHERE time = (SELECT max(time) FROM {table}) AND depth != {BOTTOM_DEPTH}").result_rows
        _WATER[table] = {(int(x), int(y)) for x, y in rows}
    return _WATER[table]


def level_weights(levels: list[float], d0: float, d1: float) -> tuple[list[float], list[float]]:
    """The levels whose layer overlaps [d0, d1] and that overlap in metres;
    a zero-width range takes the one level whose layer holds it, and a range
    below the deepest layer none."""
    bounds = [0.0] + [(a + b) / 2 for a, b in zip(levels, levels[1:])]
    bounds.append(levels[-1] + (levels[-1] - bounds[-1]) if len(levels) > 1 else levels[-1] + 1)
    picked = [(lv, min(b, d1) - max(a, d0)) for lv, a, b in zip(levels, bounds, bounds[1:])]
    picked = [(lv, w) for lv, w in picked if w > 0]
    if not picked:
        k = next((k for k, b in enumerate(bounds[1:]) if d0 < b), None)
        picked = [(levels[k], 1.0)] if k is not None else []
    return [p[0] for p in picked], [p[1] for p in picked]


def model_area(variable: str, lat: float, lon: float, radius_km: float,
               depth_min: float, depth_max: float, source: str = "SalishSeaCast", polygon: list | None = None) -> dict:
    check_source_var(source, variable)
    ring = check_polygon(polygon)
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        raise ValueError("lat/lon out of range")
    if not 0 < radius_km <= MAX_RADIUS_KM:
        raise ValueError(f"radiusKm must be in (0, {MAX_RADIUS_KM}]")
    if depth_max < depth_min:
        raise ValueError("depthMax must not be above depthMin")
    table = DAILY_TABLE_BY_SOURCE[source]
    out = {"variable": variable, "source": source, "cells": 0, "sampled": 0, "stride": 1, "levels": [],
           "time": [], "value": [], "climatology": None}

    client = get_ch_client()
    try:
        tree, gx, gy = grid_lookup._build_kdtree(GRID_TABLE_BY_SOURCE[source])
        plon, plat = np.radians(tree.data[:, 0]), np.radians(tree.data[:, 1])
        a = (np.sin((plat - math.radians(lat)) / 2) ** 2
             + np.cos(plat) * math.cos(math.radians(lat)) * np.sin((plon - math.radians(lon)) / 2) ** 2)
        inside = 2 * 6_371_008.8 * np.arcsin(np.sqrt(a)) <= radius_km * 1000
        if ring:
            idx = np.flatnonzero(inside)
            inside[idx] = in_polygon(tree.data[idx, 0], tree.data[idx, 1], ring)
        water = _water_cells(client, table)
        cells = [(int(x), int(y)) for x, y in zip(gx[inside], gy[inside]) if (int(x), int(y)) in water]
        if not cells:
            return out
        stride = max(1, math.ceil(math.sqrt(len(cells) / TARGET_CELLS)))
        sampled = [c for c in cells if c[0] % stride == 0 and c[1] % stride == 0] or cells[:1]
        levels, weights = level_weights(_get_depth_levels(client, table), depth_min, depth_max)
        if not levels:
            return out
        out.update(cells=len(cells), sampled=len(sampled), stride=stride, levels=[round(lv, 2) for lv in levels])

        col = f"{variable}_mean"
        # A literal tuple list (our own ints) so the primary key prunes; has() over an array param wouldn't.
        cells_sql = ", ".join(f"({x}, {y})" for x, y in sampled)
        # shortcut: cells weigh equally; LiveOcean's widen offshore, so weight by cell area if that skews a wide circle.
        rows = client.query(
            f"SELECT time, avgWeighted({col}, transform(depth, {{lv:Array(Float32)}}, {{w:Array(Float64)}}, 0.)) "
            f"FROM {table} WHERE (gridX, gridY) IN ({cells_sql}) "
            f"AND has({{lv:Array(Float32)}}, depth) AND NOT isNaN({col}) GROUP BY time ORDER BY time",
            parameters={"lv": levels, "w": weights},
        ).result_rows
    finally:
        client.close()

    rows = [(t, float(v)) for t, v in rows if v is not None and math.isfinite(float(v))]
    out["time"] = [t.isoformat() for t, _ in rows]
    out["value"] = [round(v, 6) for _, v in rows]
    if SOURCES[source].get("capabilities", {}).get("climatology", False):
        by_day: dict[str, list[float]] = {}
        for t, v in rows:
            if t.year <= CLIM_LAST_YEAR:
                by_day.setdefault(f"{t.month:02d}-{t.day:02d}", []).append(v)
        if by_day:
            years = [t.year for t, _ in rows if t.year <= CLIM_LAST_YEAR]
            out["climatology"] = {
                "years": [min(years), max(years)],
                # Per calendar day: mean, min and max of the area's daily means across years.
                "days": {k: [round(sum(v) / len(v), 6), round(min(v), 6), round(max(v), 6)] for k, v in sorted(by_day.items())},
            }
    return out

