#!/usr/bin/env python3
"""extract_profile.py

Extract a vertical profile (depth vs. value) for an ocean variable at a
coordinate and datetime, from ClickHouse. Mirrors extractTimeseries.py's
ClickHouse pattern but fixes time and returns all depth levels instead of
fixing depth and returning all times.

Examples:
  python modules/extract_profile.py --source SalishSeaCast --var temperature \
      --lat 49.2 --lon -123.5 --dt 2023-01-15T12:00:00
"""
from __future__ import annotations

import argparse
import math
from typing import List, Optional

import pandas as pd

from modules.clickhouse_helpers import get_ch_client
from modules.extractTimeseries import (
    ALLOWED_VARIABLES,
    BOTTOM_DEPTH,
    DAILY_TABLE_BY_SOURCE,
    DATA_TABLE_BY_SOURCE,
    GRID_TABLE_BY_SOURCE,
    SOURCES,
    _find_nearest_grid_point,
    check_source_var,
)

# Requested `dt` must resolve to an available row within one model step
# (1 h for SalishSeaCast) of this many seconds, else we treat it as "no data
# at that time" rather than silently snapping to a far-off step.
TIME_MATCH_TOLERANCE_S = 3600


def _find_nearest_time(client, table: str, grid_x: int, grid_y: int, target: pd.Timestamp,
                       tolerance_s: int = TIME_MATCH_TOLERANCE_S) -> pd.Timestamp:
    """Return the available `time` at (grid_x, grid_y) nearest to `target`.

    Raises RuntimeError if the cell has no rows at all, or if the nearest
    available time is farther than `tolerance_s` away.
    """
    query = f"""
        SELECT time, abs(dateDiff('second', time, toDateTime(%(target)s))) AS diff_s
        FROM {table}
        WHERE gridX = %(gx)s AND gridY = %(gy)s
        ORDER BY diff_s ASC
        LIMIT 1
    """
    result = client.query(query, parameters={"target": target, "gx": grid_x, "gy": grid_y})
    if not result.result_rows:
        raise RuntimeError(
            f"No data available for grid point (gridX={grid_x}, gridY={grid_y}) at any time."
        )
    nearest_time, diff_s = result.result_rows[0]
    if diff_s > tolerance_s:
        raise RuntimeError(
            f"Requested datetime {target} has no matching data within "
            f"{tolerance_s}s at this location; nearest available time is "
            f"{nearest_time} ({diff_s}s away)."
        )
    return pd.Timestamp(nearest_time)


def extract_profile(
    *,
    source: str,
    var: str,
    lat: float,
    lon: float,
    dt: str,
    bin_mode: str = "hourly",
    verbose: bool = False,
) -> List[dict]:
    """Extract a vertical profile for `var` at (lat, lon, dt) from ClickHouse.

    `bin_mode` picks what the profile represents at each depth:
      "hourly"  — the actual model value at the nearest available hour to `dt`
                  (original behaviour).
      "daily"   — the pre-aggregated mean for `dt`'s calendar day, off the same
                  `SalishSeaCast_daily` table the Depth tab's daily section reads.
      "monthly" — the mean of that table's daily rows across `dt`'s calendar
                  month.
    Matches the Depth tab's own bin-mode semantics, so a profile requested at
    whatever resolution the heatmap is currently showing reads as "this is
    what that heatmap column represents" rather than always the raw instant.

    Returns a list of {"depth": float, "value": float} dicts, sorted
    ascending by depth. Raises RuntimeError/ValueError on bad input or
    out-of-domain coordinates/time (caller maps these to HTTP 400/500).
    """
    check_source_var(source, var)
    if bin_mode not in ("hourly", "daily", "monthly"):
        raise ValueError(f"Unsupported bin_mode '{bin_mode}'. Supported: hourly, daily, monthly.")

    try:
        target_dt = pd.to_datetime(dt)
    except Exception as exc:
        raise ValueError(f"Could not parse datetime '{dt}': {exc}")

    table = DATA_TABLE_BY_SOURCE[source]
    daily_table = DAILY_TABLE_BY_SOURCE[source]
    grid_table = GRID_TABLE_BY_SOURCE[source]
    # A profile plots depth downwards, so a source's -1 bottom rows stay out.
    no_bottom = f"AND depth != {BOTTOM_DEPTH}"

    client = get_ch_client()
    try:
        grid_x, grid_y, grid_lat, grid_lon, _ = _find_nearest_grid_point(client, grid_table, lat, lon, source=source)
        if verbose:
            print(f"Nearest grid point: gridX={grid_x} gridY={grid_y} lat={grid_lat} lon={grid_lon}", flush=True)

        if bin_mode == "hourly":
            resolved_time = _find_nearest_time(client, table, grid_x, grid_y, target_dt,
                                               SOURCES[source]["step_hours"] * TIME_MATCH_TOLERANCE_S)
            if verbose:
                print(f"Resolved time: requested={target_dt} -> nearest={resolved_time}", flush=True)
            query = f"""
                SELECT depth, {var} AS value
                FROM {table}
                WHERE gridX = %(gx)s AND gridY = %(gy)s AND time = %(t)s {no_bottom}
                ORDER BY depth ASC
            """
            rows = client.query(query, parameters={"gx": grid_x, "gy": grid_y, "t": resolved_time}).result_rows
        elif bin_mode == "daily":
            day = target_dt.date().isoformat()
            query = f"""
                SELECT depth, {var}_mean AS value
                FROM {daily_table}
                WHERE gridX = %(gx)s AND gridY = %(gy)s AND time = toDate(%(day)s) {no_bottom}
                ORDER BY depth ASC
            """
            rows = client.query(query, parameters={"gx": grid_x, "gy": grid_y, "day": day}).result_rows
        else:  # monthly — same source table as "daily", rolled up a second time
            month_start = target_dt.replace(day=1).date().isoformat()
            query = f"""
                SELECT depth, avg({var}_mean) AS value
                FROM {daily_table}
                WHERE gridX = %(gx)s AND gridY = %(gy)s AND toStartOfMonth(time) = toDate(%(month)s) {no_bottom}
                GROUP BY depth
                ORDER BY depth ASC
            """
            rows = client.query(query, parameters={"gx": grid_x, "gy": grid_y, "month": month_start}).result_rows

        # Daily/monthly aggregates can average down to NULL, and NaN can still reach
        # the hourly table; either would break the JSON response, so drop both.
        return [{"depth": float(d), "value": float(v)} for d, v in rows if v is not None and math.isfinite(v)]
    finally:
        client.close()


def main(argv: Optional[list] = None) -> int:
    p = argparse.ArgumentParser(description="Extract a vertical profile for an ocean variable at a coordinate/datetime from ClickHouse")
    p.add_argument("--source", default="SalishSeaCast", choices=sorted(SOURCES), help="Data source")
    p.add_argument("--var", "-v", required=True, choices=sorted(ALLOWED_VARIABLES), help="Variable name to extract")
    p.add_argument("--lat", "-a", type=float, required=True, help="Latitude (required)")
    p.add_argument("--lon", "-o", type=float, required=True, help="Longitude (required)")
    p.add_argument("--dt", required=True, help="Target datetime (ISO-8601-ish string)")
    p.add_argument("--bin-mode", default="hourly", choices=["hourly", "daily", "monthly"], help="Aggregation resolution")
    p.add_argument("--verbose", "-V", action="store_true", help="Verbose output")

    args = p.parse_args(argv)

    profile = extract_profile(
        source=args.source,
        var=args.var,
        lat=args.lat,
        lon=args.lon,
        dt=args.dt,
        bin_mode=args.bin_mode,
        verbose=args.verbose,
    )
    print("depth,value")
    for row in profile:
        print(f"{row['depth']},{row['value']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
