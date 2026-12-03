"""
Ocean Analysis Module for the Analysis Builder.

Provides query functions that read a model source's daily and grid tables
(e.g. SalishSeaCast_daily / grid_SSC) for the Analysis Builder frontend. The frontend resolves a
polygon to a flat regionally-averaged daily timeseries via these helpers,
then computes climatology, trend, threshold, streak, and extreme-value
analytics client-side.
"""

import math
import logging
from typing import List, Tuple

from modules.clickhouse_helpers import get_ch_client as _get_ch_client
from modules.extractTimeseries import (
    DAILY_TABLE_BY_SOURCE, GRID_TABLE_BY_SOURCE, _find_grid_points_in_polygon, _find_nearest_grid_point,
    _resolve_depth, check_source_var,
)

logger = logging.getLogger(__name__)


def lookup_nearest_grid_cell(lat: float, lon: float, source: str = "SalishSeaCast") -> List[Tuple[int, int]]:
    """The nearest (gridX, gridY), as a one-item list. Uses the shared lookup,
    so a point farther than MAX_GRID_DIST_KM from the model raises
    OutsideDomainError, as on every other point endpoint."""
    grid_x, grid_y, _, _, _ = _find_nearest_grid_point(
        _get_ch_client(), GRID_TABLE_BY_SOURCE[source], lat, lon, source=source)
    return [(grid_x, grid_y)]


def lookup_grid_cells_for_polygon(polygon_coords: List[Tuple[float, float]],
                                  source: str = "SalishSeaCast") -> List[Tuple[int, int]]:
    """The (gridX, gridY) cells of `source`'s grid inside a GeoJSON-style
    [(lon, lat), ...] polygon."""
    if not polygon_coords:
        return []
    return _find_grid_points_in_polygon(_get_ch_client(), GRID_TABLE_BY_SOURCE[source], polygon_coords)


def query_region_timeseries(
    grid_points: List[Tuple[int, int]],
    depth: float,
    variable: str,
    stat: str,
    year_range: List[int],
    source: str = "SalishSeaCast",
) -> dict:
    """
    Returns the regionally-averaged daily timeseries for `{variable}_{stat}`
    across `grid_points`, at the depth level nearest to `depth` and
    restricted to `year_range`. No seasonal filtering or per-year split is
    applied here — the frontend derives climatology, trend, threshold
    counts, streaks, and extremes from this flat series.

    SalishSeaCast_daily stores only daily means, so `stat` must be "mean".

    Returns: {"data": [{"time": "YYYY-MM-DD", "value": ...}, ...]}
    """
    # Both go into the SQL as a column name, so only known values pass.
    check_source_var(source, variable)
    if stat != "mean":
        raise ValueError(f"Unsupported statistic '{stat}': the model archive stores daily means only")
    column_name = f"{variable}_mean"
    daily_table = DAILY_TABLE_BY_SOURCE[source]

    client = _get_ch_client()

    # Depth levels are uniform across a source's grid, so any grid point in
    # the selection can resolve the nearest available level.
    grid_x, grid_y = grid_points[0]
    depth_sel = _resolve_depth(client, daily_table, grid_x, grid_y, depth)
    if depth_sel is None:
        return {"data": []}

    params = {
        "grid_points": grid_points,
        "depth": depth_sel,
        "min_year": year_range[0],
        "max_year": year_range[1],
    }

    query = f"""
        SELECT time, avg({column_name}) AS val
        FROM {daily_table}
        WHERE (gridX, gridY) IN %(grid_points)s
          AND depth = %(depth)s
          AND toYear(time) BETWEEN %(min_year)s AND %(max_year)s
        GROUP BY time
        ORDER BY time
    """

    result = client.query(query, parameters=params)

    return {
        "data": [
            {"time": str(t), "value": (None if math.isnan(fv := float(v)) else round(fv, 6)) if v is not None else None}
            for t, v in result.result_rows
        ]
    }
