#!/usr/bin/env python3
"""extractTimeseries.py

Extract a time series for an ocean variable at a coordinate from ClickHouse.

For each supported `source`, the nearest grid cell to (lat, lon) is looked up
in that source's grid table (e.g. `grid_SSC`), then the requested variable is
read from the source's 4D data table (e.g. `SalishSeaCast_hourly`) for that
grid cell over the requested time range.

When `depth` is given, the available depth level nearest to it is selected
(use `depth=-1` to select the deepest/bottom level) and a single (time,
value) series is returned. When `depth` is omitted, every depth level is
returned as a DataFrame with `time`, `depth`, `value` columns.

Each row in the hourly table already holds one raw value per hour, so no
mean/min/max aggregation is involved.

Examples:
  python modules/extractTimeseries.py --source SalishSeaCast --var temperature \
      --lat 49.2 --lon -123.5 --depth 5 \
      --from-date 2023-01-01T00:00:00 --to-date 2023-01-31T23:59:59
"""
from __future__ import annotations

import argparse
from typing import List, Optional, Tuple, Union

import numpy as np
import pandas as pd

from modules.clickhouse_helpers import get_ch_client

from shared.variable_config import load_variable_config

# Model sources and their tables, from shared/variable_config.yml's `sources:`.
SOURCES: dict = load_variable_config()["sources"]

# ClickHouse table holding the 4D (time, depth, gridX, gridY, <variables>) data per source
DATA_TABLE_BY_SOURCE = {name: s["data_table"] for name, s in SOURCES.items()}

# Daily mean/min/max table (`{var}_mean` etc.) per source
DAILY_TABLE_BY_SOURCE = {name: s["daily_table"] for name, s in SOURCES.items()}

# ClickHouse table mapping gridX/gridY to longitude/latitude per source
GRID_TABLE_BY_SOURCE = {name: s["grid_table"] for name, s in SOURCES.items()}

# Columns any data table has. Variables are interpolated into SQL as column
# names, so membership here (or in a source's list) is also the injection guard.
ALLOWED_VARIABLES = {v for s in SOURCES.values() for v in s["variables"]}

MAX_GRID_DIST_KM = 25.0

# Human name for the model domain, used in the out-of-domain message below.
DOMAIN_LABEL_BY_SOURCE = {name: s.get("domain_label", f"{name} model domain") for name, s in SOURCES.items()}

# Depth value a source stores its bottom layer under as real rows (LiveOcean);
# SalishSeaCast has none, and -1 there means "its deepest level".
BOTTOM_DEPTH = -1.0


def check_source_var(source: str, var: str) -> None:
    """ValueError unless `source` is known and has `var` as a column."""
    if source not in SOURCES:
        raise ValueError(f"Unknown source '{source}'. Supported sources: {sorted(SOURCES)}")
    if var not in SOURCES[source]["variables"]:
        raise ValueError(f"Unknown variable '{var}' for {source}. Supported variables: {sorted(SOURCES[source]['variables'])}")


def has_bottom_rows(source: str) -> bool:
    """Whether the source stores its bottom layer as depth -1 rows, which
    every all-depth query must leave out."""
    return BOTTOM_DEPTH in SOURCES[source]["depths"]


_TABLES_WITH_BOTTOM = {
    t for name in SOURCES if has_bottom_rows(name)
    for t in (DATA_TABLE_BY_SOURCE[name], DAILY_TABLE_BY_SOURCE[name])
}


class OutsideDomainError(RuntimeError):
    """Raised when a coordinate has no model grid cell within `max_distance_km`.

    Carries the numbers rather than only a sentence so callers can present
    "you clicked outside the model" as its own UI state instead of a generic
    failure: SERVER.py turns it into a structured 400 body and the frontend
    reads `code` to swap a red error alert for an informational note.

    Every field is passed through to `super().__init__` on purpose. Exceptions
    pickle via `Exception.__reduce__`, which rebuilds them as `cls(*args)` and
    so drops any attribute assigned outside the constructor — and
    `extract_timeseries` runs in a `ProcessPoolExecutor`, so this instance
    makes that round trip before SERVER.py ever sees it.
    """

    code = "outside_model_domain"

    def __init__(
        self,
        lat: float,
        lon: float,
        distance_km: float,
        max_distance_km: float,
        nearest_lat: Optional[float] = None,
        nearest_lon: Optional[float] = None,
        domain_label: str = "model domain",
    ):
        super().__init__(lat, lon, distance_km, max_distance_km, nearest_lat, nearest_lon, domain_label)
        self.lat = float(lat)
        self.lon = float(lon)
        self.distance_km = float(distance_km)
        self.max_distance_km = float(max_distance_km)
        self.nearest_lat = None if nearest_lat is None else float(nearest_lat)
        self.nearest_lon = None if nearest_lon is None else float(nearest_lon)
        self.domain_label = domain_label

    @property
    def message(self) -> str:
        return (
            f"({self.lat:.4f}, {self.lon:.4f}) is outside the {self.domain_label} \u2014 "
            f"the nearest model grid cell is {self.distance_km:.1f} km away "
            f"(limit {self.max_distance_km:.0f} km)."
        )

    def __str__(self) -> str:  # default would render the raw args tuple
        return self.message

    def to_payload(self) -> dict:
        """The `error` object SERVER.py puts alongside the plain-string `detail`."""
        return {
            "code": self.code,
            "message": self.message,
            "distanceKm": round(self.distance_km, 1),
            "maxDistanceKm": self.max_distance_km,
            "requested": {"lat": self.lat, "lon": self.lon},
            "nearest": (
                None if self.nearest_lat is None
                else {"lat": self.nearest_lat, "lon": self.nearest_lon}
            ),
        }

# Maximum allowed gap (meters) between a requested depth and the nearest
# depth actually present at a grid cell. Native sigma levels are discrete and
# bathymetry-truncated per cell, so without this a request for e.g. 400m at a
# shallow coastal cell would silently return that cell's shallowest level
# instead of signalling "no data here".
DEPTH_MATCH_TOLERANCE_M = 0.1

# Depth levels are uniform across a source's grid — every cell has the same
# discrete set. Cached per table per process to avoid a per-request full-table
# scan. Real depths only: a source's -1 bottom rows aren't a level.
_CACHED_DEPTHS: dict[str, list[float]] = {}


def _get_depth_levels(client, table: str) -> list[float]:
    if table not in _CACHED_DEPTHS:
        # One time step holds every level; the full table took ~9 s.
        result = client.query(
            f"SELECT DISTINCT depth FROM {table} WHERE time = (SELECT max(time) FROM {table}) "
            f"AND depth != {BOTTOM_DEPTH} ORDER BY depth")
        _CACHED_DEPTHS[table] = [float(r[0]) for r in result.result_rows]
    return _CACHED_DEPTHS[table]


def _find_nearest_grid_point(client, grid_table: str, lat: float, lon: float, max_dist_km: float = MAX_GRID_DIST_KM, source: str = "SalishSeaCast") -> Tuple[int, int, float, float, float]:
    """Find the (gridX, gridY) cell nearest to (lat, lon) in `grid_table`.

    Returns (gridX, gridY, lat, lon, distance_km) — the distance is part of the
    result, not just the failure path, so callers can tell a click that landed
    on a cell from one that snapped several km to the edge of the domain.

    Raises RuntimeError if the grid table is empty, or OutsideDomainError if
    the nearest cell is farther than `max_dist_km` away.
    """
    select = f"""
        SELECT gridX, gridY, longitude, latitude,
               geoDistance(longitude, latitude, %(lon)s, %(lat)s) AS dist_m
        FROM {grid_table}
    """
    # 0.5-degree bounding box (~55 km at Salish Sea latitudes) pre-filters the
    # full-table scan before the geoDistance sort. Safe: max_dist_km (25 km) is
    # well inside 55 km, so the true nearest cell is always inside the box.
    result = client.query(
        select + """
        WHERE latitude BETWEEN %(lat_min)s AND %(lat_max)s
          AND longitude BETWEEN %(lon_min)s AND %(lon_max)s
        ORDER BY dist_m ASC
        LIMIT 1
        """,
        parameters={
            "lon": lon, "lat": lat,
            "lat_min": lat - 0.5, "lat_max": lat + 0.5,
            "lon_min": lon - 0.5, "lon_max": lon + 0.5,
        },
    )
    if not result.result_rows:
        # Nothing in the box means the point is more than ~55 km out, not that
        # the table is empty — the two used to share one misleading message.
        # Re-run unfiltered (a full scan, but only on this rare path) so the
        # error can name a real distance instead of guessing: the UI puts that
        # number in front of the user, and ">0.5 degrees" is not an answer.
        result = client.query(
            select + " ORDER BY dist_m ASC LIMIT 1",
            parameters={"lon": lon, "lat": lat},
        )
        if not result.result_rows:
            raise RuntimeError(f"Grid table '{grid_table}' is empty or not found")
        _, _, far_lon, far_lat, far_dist_m = result.result_rows[0]
        raise OutsideDomainError(
            lat=lat,
            lon=lon,
            distance_km=far_dist_m / 1000.0,
            max_distance_km=max_dist_km,
            nearest_lat=float(far_lat),
            nearest_lon=float(far_lon),
            domain_label=DOMAIN_LABEL_BY_SOURCE.get(source, "model domain"),
        )

    grid_x, grid_y, grid_lon, grid_lat, dist_m = result.result_rows[0]
    dist_km = dist_m / 1000.0
    if dist_km > max_dist_km:
        raise OutsideDomainError(
            lat=lat,
            lon=lon,
            distance_km=dist_km,
            max_distance_km=max_dist_km,
            nearest_lat=float(grid_lat),
            nearest_lon=float(grid_lon),
            domain_label=DOMAIN_LABEL_BY_SOURCE.get(source, "model domain"),
        )
    return int(grid_x), int(grid_y), float(grid_lat), float(grid_lon), float(dist_km)


def _find_grid_points_in_polygon(client, grid_table: str, polygon: List[Tuple[float, float]]) -> List[Tuple[int, int]]:
    """Find all (gridX, gridY) cells inside `polygon` (a [(lon, lat), ...] ring) in `grid_table`.

    Mirrors modules/ocean_analysis.py's lookup_grid_cells_for_polygon. Coordinates are cast to
    float before being interpolated into the query since ClickHouse doesn't support a parameter
    type for arrays of tuples — Pydantic has already validated them as floats by this point.
    """
    lons = [float(p[0]) for p in polygon]
    lats = [float(p[1]) for p in polygon]
    min_lon, max_lon = min(lons), max(lons)
    min_lat, max_lat = min(lats), max(lats)
    polygon_sql = "[" + ", ".join(f"({lon}, {lat})" for lon, lat in zip(lons, lats)) + "]"

    query = f"""
        SELECT gridX, gridY
        FROM {grid_table}
        WHERE longitude BETWEEN {min_lon} AND {max_lon}
          AND latitude BETWEEN {min_lat} AND {max_lat}
          AND pointInPolygon((longitude, latitude), {polygon_sql})
    """
    result = client.query(query)
    return [(int(r[0]), int(r[1])) for r in result.result_rows]


def _resolve_depth(client, table: str, grid_x: int, grid_y: int, depth: float) -> Optional[float]:
    """Return the available depth level nearest to `depth`.

    `depth == -1` selects the bottom: the source's own -1 rows where it
    stores them (LiveOcean), else its deepest level.
    Otherwise, the nearest available level must be within
    `DEPTH_MATCH_TOLERANCE_M` of `depth` or this returns None — a depth
    deeper than the local water column should mean "no data", not silently
    fall back to the cell's shallowest/deepest level.
    """
    depths = _get_depth_levels(client, table)
    if not depths:
        return None
    if float(depth) == BOTTOM_DEPTH:
        return BOTTOM_DEPTH if table in _TABLES_WITH_BOTTOM else max(depths)
    closest = min(depths, key=lambda d: abs(d - depth))
    if abs(closest - depth) > DEPTH_MATCH_TOLERANCE_M:
        return None
    return closest


def _nearest_level_index(depth: float, levels: list[float]) -> int:
    """Index into `levels` (ascending) of the level nearest `depth`."""
    best_i, best_dist = 0, float("inf")
    for i, lvl in enumerate(levels):
        dist = abs(lvl - depth)
        if dist < best_dist:
            best_dist, best_i = dist, i
    return best_i


def extract_timeseries(
    *,
    source: str,
    var: str,
    lat: Optional[float] = None,
    lon: Optional[float] = None,
    polygon: Optional[List[Tuple[float, float]]] = None,
    depth: Optional[float] = None,
    from_date: Optional[str] = None,
    to_date: Optional[str] = None,
    verbose: bool = False,
) -> Union[Tuple[pd.Series, pd.Series], pd.DataFrame]:
    """Extract the hourly time series for `var` from ClickHouse.

    Accepts either:
      - lat + lon (point mode): the single nearest grid cell, or
      - polygon (area mode): a [(lon, lat), ...] ring; every grid cell inside it
        is averaged together per timestamp.

    When `depth` is provided, returns `(times, values)` as a tuple of
    pd.Series. When `depth` is None, returns a `pd.DataFrame` with columns
    `time`, `depth`, `value` covering every available depth level.

    Exceptions are raised on errors; caller should catch and handle them.
    """
    has_polygon = polygon is not None and len(polygon) >= 3
    if not has_polygon and (lat is None or lon is None):
        raise ValueError("Provide either a polygon (area mode) or lat + lon (point mode)")

    if verbose:
        print("########### Extracting timeseries with parameters: ###########", flush=True)
        print(f"Source: {source}", flush=True)
        print(f"Variable: {var}", flush=True)
        if has_polygon:
            print(f"Polygon: {polygon}", flush=True)
        else:
            print(f"Latitude: {lat}", flush=True)
            print(f"Longitude: {lon}", flush=True)
        print(f"Depth: {depth}", flush=True)
        print(f"From date: {from_date}", flush=True)
        print(f"To date: {to_date}", flush=True)

    check_source_var(source, var)

    table = DATA_TABLE_BY_SOURCE[source]
    grid_table = GRID_TABLE_BY_SOURCE[source]

    client = get_ch_client()
    try:
        if has_polygon:
            assert polygon is not None
            grid_points = _find_grid_points_in_polygon(client, grid_table, polygon)
            if not grid_points:
                raise RuntimeError("The selected polygon area does not cover any active marine grid cells.")
            if verbose:
                print(f"Grid points in polygon: {len(grid_points)}", flush=True)
        else:
            assert lat is not None and lon is not None
            grid_x, grid_y, grid_lat, grid_lon, _ = _find_nearest_grid_point(client, grid_table, lat, lon, source=source)
            if verbose:
                print(f"Nearest grid point in ClickHouse: gridX={grid_x} gridY={grid_y} lat={grid_lat} lon={grid_lon}", flush=True)
            grid_points = [(grid_x, grid_y)]

        where = ["(gridX, gridY) IN %(grid_points)s"]
        params: dict = {"grid_points": grid_points}
        if from_date is not None:
            where.append("time >= %(from_time)s")
            params["from_time"] = pd.to_datetime(from_date)
        if to_date is not None:
            where.append("time <= %(to_time)s")
            params["to_time"] = pd.to_datetime(to_date)

        if depth is None:
            if has_bottom_rows(source):
                where.append(f"depth != {BOTTOM_DEPTH}")
            # avg() is a no-op for point mode (one grid cell per group) and averages
            # across cells for area mode — one query path covers both.
            query = (
                f"SELECT time, depth, avg({var}) AS value FROM {table} "
                f"WHERE {' AND '.join(where)} GROUP BY time, depth ORDER BY time, depth"
            )
            result = client.query(query, parameters=params)
            if not result.result_rows:
                raise RuntimeError("No data found in ClickHouse for the requested time range")

            df = pd.DataFrame(result.result_rows, columns=["time", "depth", "value"])
            df["time"] = pd.to_datetime(df["time"])
            df["depth"] = df["depth"].astype(float)
            df["value"] = df["value"].astype(float)
            df = (
                df.drop_duplicates(subset=["time", "depth"])
                .sort_values(by=["time", "depth"])
                .reset_index(drop=True)
            )
            return df

        # Depth levels are uniform across the SSC grid, so any grid point in the
        # selection can resolve the nearest available level (same assumption used
        # by ocean_analysis.py's query_region_timeseries for polygon aggregation).
        gx0, gy0 = grid_points[0]
        depth_sel = _resolve_depth(client, table, gx0, gy0, depth)
        if depth_sel is None:
            raise RuntimeError(
                f"No data available at depth {depth}m for grid point (gridX={gx0}, gridY={gy0}). "
                f"The water column at this location may not extend to that depth."
            )
        if verbose:
            print(f"Selecting depth {depth_sel} nearest to requested depth {depth}", flush=True)

        where.append("depth = %(depth)s")
        params["depth"] = depth_sel
        query = f"SELECT time, avg({var}) AS value FROM {table} WHERE {' AND '.join(where)} GROUP BY time ORDER BY time"
        result = client.query(query, parameters=params)
        if not result.result_rows:
            raise RuntimeError("No data found in ClickHouse for the requested time range")

        df = pd.DataFrame(result.result_rows, columns=["time", "value"])
        df["time"] = pd.to_datetime(df["time"])
        df["value"] = df["value"].astype(float)
        df = df.drop_duplicates(subset="time").sort_values(by="time").reset_index(drop=True)
        return df.time, df.value
    finally:
        client.close()


def main(argv: Optional[list] = None) -> int:
    p = argparse.ArgumentParser(description="Extract a time series for an ocean variable at a coordinate from ClickHouse")
    p.add_argument("--source", default="SalishSeaCast", choices=sorted(DATA_TABLE_BY_SOURCE), help="Data source")
    p.add_argument("--var", "-v", required=True, choices=sorted(ALLOWED_VARIABLES), help="Variable name to extract")
    p.add_argument("--lat", "-a", type=float, required=True, help="Latitude (required)")
    p.add_argument("--lon", "-o", type=float, required=True, help="Longitude (required)")
    p.add_argument("--depth", type=float, default=None,
                   help="Depth value to select (-1 for the deepest/bottom level); omit to extract all depth levels")
    p.add_argument("--from-date", required=False, default=None, help="Start datetime (ISO-8601); omit to extract all times")
    p.add_argument("--to-date", required=False, default=None, help="End datetime (ISO-8601); omit to extract all times")
    p.add_argument("--output", "-O", default=None, help="CSV output file")
    p.add_argument("--verbose", "-V", action="store_true", help="Verbose output")

    args = p.parse_args(argv)

    result = extract_timeseries(
        source=args.source,
        var=args.var,
        lat=args.lat,
        lon=args.lon,
        depth=args.depth,
        from_date=args.from_date,
        to_date=args.to_date,
        verbose=args.verbose,
    )

    if isinstance(result, pd.DataFrame):
        # All-depths result
        if args.output:
            result.to_csv(args.output, index=False)
            if args.verbose:
                print(f"Wrote {len(result)} rows to {args.output}")
        else:
            print("time,depth,value")
            for _, row in result.iterrows():
                v = float(row["value"])
                t = pd.Timestamp(row["time"])
                print(f"{t.isoformat()},{row['depth']},{'' if np.isnan(v) else v}")
    else:
        times, values = result
        if args.output:
            pd.DataFrame({"time": times, "value": values}).to_csv(args.output, index=False)
            if args.verbose:
                print(f"Wrote {len(times)} rows to {args.output}")
        else:
            print("time,value")
            for t, v in zip(times, values):
                print(f"{t.isoformat()},{'' if np.isnan(v) else v}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
