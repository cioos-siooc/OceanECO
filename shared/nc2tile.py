#!/usr/bin/env python3
"""Reproject NetCDF variables to Web-Mercator and write per-timestep grayscale PNGs.

Behavior (defaults chosen according to your inputs):
- Uses xarray to open a `ds_data` NetCDF file (contains variables and time). Lat/lon grid is read from the ClickHouse `grid_SSC` table.
- Reads lat/lon arrays from a ClickHouse grid table (`grid_SSC` for the CLI path; any source's `grid_table` for `render_tile_from_db`; columns: gridX, gridY, latitude, longitude). If ClickHouse cannot be reached or the grid is missing the script will raise an error and exit.
- For each variable in `ds_data` (or a selected subset) and for each time step,
  regrids the variable from the source curvilinear grid to a regular Web-Mercator (EPSG:3857) grid
  using `scipy.interpolate.griddata` (linear interpolation by default).
- Preserves aspect ratio; target max dimension defaults to 2048 px.
- Scales values to grayscale using a *global* min/max per variable across all times.
- Writes PNGs with transparent alpha for NaN values and a JSON sidecar containing lon/lat bounds for Mapbox placement.

Dependencies:
- xarray, numpy, scipy, pyproj, pillow (PIL), tqdm (optional)

Example usage:

    python nc2tile.py  
      --data ds_data.nc  
      --vars dissolved_inorganic_carbon,total_alkalinity 
      --outdir output --max-dim 2048 --interp linear

If you'd like different defaults (resolution, interpolation method, etc.) change options.
"""

from __future__ import annotations

import argparse
import json
import math
import os
from functools import partial
from typing import List, Tuple, Optional
import multiprocessing
from concurrent.futures import ProcessPoolExecutor, as_completed

import numpy as np
import xarray as xr
from scipy.interpolate import griddata
from scipy.spatial import Delaunay, cKDTree
from PIL import Image
from urllib.parse import urlparse

import clickhouse_connect

from shared.variable_config import get_source, load_variable_config

try:
    from pyproj import Transformer
except Exception:
    Transformer = None

# module-level cache for grids loaded from DB, keyed by grid table
GRID_CACHE: dict = {}
# On-disk cache for grid_SSC (path kept for existing deployments); other grid
# tables get a sibling file named after the table (see _grid_cache_path).
GRID_CACHE_PATH = os.getenv("GRID_CACHE_PATH", "/opt/data/cache/oa_grid_cache.npz")
INTERP_CACHE = {}
INTERP_CACHE_DIR = os.getenv("INTERP_CACHE_DIR", "/opt/data/cache")

import logging

try:
    from tqdm import tqdm
except Exception:  # optional
    tqdm = None

logger = logging.getLogger("nc2tile")





# ---- ClickHouse helpers for curvilinear grid ---------------------------------

def _get_ch_client():
    """Return a clickhouse_connect client, local or remote (same CH_* env
    convention as api/modules/clickhouse_helpers.py and process/SSC/config.py)."""
    use_remote = os.getenv('CH_USE_REMOTE', '').strip().lower() in ('1', 'true', 'yes')
    ch_user = os.getenv('CH_USER', 'default')
    ch_password = os.getenv('CH_PASSWORD', os.getenv('CLICKHOUSE_PASSWORD', ''))
    if use_remote:
        remote_url = os.getenv('CH_REMOTE_URL', '')
        if not remote_url:
            raise RuntimeError('CH_USE_REMOTE is set but CH_REMOTE_URL is empty')
        url = remote_url if '://' in remote_url else f'https://{remote_url}'
        parsed = urlparse(url)
        secure = parsed.scheme != 'http'
        port = parsed.port or (8443 if secure else 8123)
        user = parsed.username or os.getenv('CH_REMOTE_USER', ch_user)
        password = parsed.password or os.getenv('CH_REMOTE_PASSWORD', ch_password)
        return clickhouse_connect.get_client(
            host=parsed.hostname, port=port, username=user, password=password, secure=secure,
        )
    return clickhouse_connect.get_client(
        host=os.getenv('CH_HOST', 'localhost'), port=int(os.getenv('CH_PORT', '8123')),
        username=ch_user, password=ch_password,
    )


def _load_grid_cache(path: str) -> Tuple[np.ndarray, np.ndarray] | None:
    try:
        if os.path.exists(path):
            data = np.load(path)
            lon = data.get('lon')
            lat = data.get('lat')
            if lon is not None and lat is not None:
                return lon, lat
    except Exception:
        logger.exception("Failed to load grid cache from %s", path)
    return None


def _write_grid_cache(path: str, lon: np.ndarray, lat: np.ndarray) -> None:
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        np.savez_compressed(path, lon=lon, lat=lat)
    except Exception:
        logger.exception("Failed to write grid cache to %s", path)


def _grid_cache_path(table: str) -> str:
    if table == 'grid_SSC':
        return GRID_CACHE_PATH
    return os.path.join(os.path.dirname(GRID_CACHE_PATH), f"grid_cache_{table}.npz")


def get_grid_from_db(table: str = 'grid_SSC') -> Tuple[np.ndarray, np.ndarray]:
    """Load curvilinear grid lon/lat arrays from ClickHouse table named `table`.

    Expects columns: gridX, gridY, longitude, latitude
    Returns lon2d, lat2d shaped (nrows, ncols) aligned by sorted unique row/col indices.
    Caches result per table in module-level GRID_CACHE.
    """
    if table in GRID_CACHE:
        return GRID_CACHE[table]

    cache_path = _grid_cache_path(table)
    cached = _load_grid_cache(cache_path)
    if cached is not None:
        GRID_CACHE[table] = cached
        logger.info("Loaded grid from cache %s", cache_path)
        return cached

    client = _get_ch_client()
    result = client.query(f"SELECT gridX, gridY, longitude, latitude FROM {table}")
    rows = result.result_rows

    if not rows:
        raise ValueError(f"Grid table '{table}' is empty or missing")

    row_idxs = sorted({r[0] for r in rows})
    col_idxs = sorted({r[1] for r in rows})
    row_pos = {v: i for i, v in enumerate(row_idxs)}
    col_pos = {v: j for j, v in enumerate(col_idxs)}

    nrows = len(row_idxs)
    ncols = len(col_idxs)
    lon = np.full((nrows, ncols), np.nan, dtype=float)
    lat = np.full((nrows, ncols), np.nan, dtype=float)

    for gridX, gridY, longitude, latitude in rows:
        i = row_pos[gridX]
        j = col_pos[gridY]
        lon[i, j] = float(longitude)
        lat[i, j] = float(latitude)

    GRID_CACHE[table] = (lon, lat)
    _write_grid_cache(cache_path, lon, lat)
    logger.info("Worker loaded grid from ClickHouse table '%s' and cached to %s", table, cache_path)
    return GRID_CACHE[table]


# module-level cache for the gridX/gridY -> row/col index mapping used to
# align ClickHouse-sourced value rows onto the same (nrows, ncols) shape as
# get_grid_from_db's lon/lat arrays. Kept separate from GRID_CACHE since the
# latter may be satisfied from the on-disk .npz cache without ever re-running
# the query these positions are derived from.
GRID_INDEX_CACHE: dict = {}


def get_grid_index_maps(table: str = 'grid_SSC') -> Tuple[dict, dict, int, int]:
    """Return (row_pos, col_pos, nrows, ncols) mapping gridX/gridY -> row/col index.

    Uses the same "sorted unique gridX/gridY" convention as get_grid_from_db,
    so a values array built with these positions aligns cell-for-cell with
    that function's lon/lat arrays.
    """
    if table in GRID_INDEX_CACHE:
        return GRID_INDEX_CACHE[table]

    client = _get_ch_client()
    try:
        row_idxs = [r[0] for r in client.query(f"SELECT DISTINCT gridX FROM {table} ORDER BY gridX").result_rows]
        col_idxs = [r[0] for r in client.query(f"SELECT DISTINCT gridY FROM {table} ORDER BY gridY").result_rows]
    finally:
        client.close()

    if not row_idxs or not col_idxs:
        raise ValueError(f"Grid table '{table}' is empty or missing")

    row_pos = {v: i for i, v in enumerate(row_idxs)}
    col_pos = {v: j for j, v in enumerate(col_idxs)}
    GRID_INDEX_CACHE[table] = (row_pos, col_pos, len(row_idxs), len(col_idxs))
    return GRID_INDEX_CACHE[table]


class _PrecomputedLinearInterpolator:
    def __init__(self, pts_src: np.ndarray, tgt_pts: np.ndarray):
        self.tri = Delaunay(pts_src)
        simplices = self.tri.find_simplex(tgt_pts)
        self.valid = simplices >= 0
        self.vertices = np.where(self.valid[:, None], self.tri.simplices[simplices], 0)
        X = self.tri.transform[simplices, :2]
        Y = tgt_pts - self.tri.transform[simplices, 2]
        b = np.einsum('ijk,ik->ij', X, Y)
        w = np.c_[b, 1 - b.sum(axis=1)]
        self.weights = np.where(self.valid[:, None], w, 0.0)

    def apply(self, vals_src: np.ndarray) -> np.ndarray:
        vals = vals_src[self.vertices]
        out = (vals * self.weights).sum(axis=1)
        out[~self.valid] = np.nan
        return out


class _PrecomputedNearestInterpolator:
    def __init__(self, pts_src: np.ndarray, tgt_pts: np.ndarray):
        self.kdtree = cKDTree(pts_src)
        _, self.idx = self.kdtree.query(tgt_pts, k=1)

    def apply(self, vals_src: np.ndarray) -> np.ndarray:
        return vals_src[self.idx]


def _interp_cache_path(key: tuple, method: str) -> str:
    import hashlib
    key_hash = hashlib.md5(str(key).encode()).hexdigest()[:12]
    return os.path.join(INTERP_CACHE_DIR, f"interp_{method}_{key_hash}.npz")


def _load_interp_from_disk(path: str, method: str):
    try:
        if os.path.exists(path):
            data = np.load(path)
            if method == "linear":
                interp = _PrecomputedLinearInterpolator.__new__(_PrecomputedLinearInterpolator)
                interp.valid = data['valid']
                interp.vertices = data['vertices']
                interp.weights = data['weights']
                logger.info("Loaded linear interpolator from disk cache %s", path)
                return interp
            elif method == "nearest":
                interp = _PrecomputedNearestInterpolator.__new__(_PrecomputedNearestInterpolator)
                interp.idx = data['idx']
                logger.info("Loaded nearest interpolator from disk cache %s", path)
                return interp
    except Exception:
        logger.exception("Failed to load interp cache from %s", path)
    return None


def _save_interp_to_disk(path: str, interp, method: str) -> None:
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        if method == "linear":
            np.savez_compressed(path, valid=interp.valid, vertices=interp.vertices, weights=interp.weights)
        elif method == "nearest":
            np.savez_compressed(path, idx=interp.idx)
        logger.info("Saved %s interpolator to disk cache %s", method, path)
    except Exception:
        logger.exception("Failed to save interp cache to %s", path)


def _get_interpolator(method: str, pts_src: np.ndarray, tgt_pts: np.ndarray, grid_sig: Tuple) -> object | None:
    key = (method, grid_sig, pts_src.shape[0], tgt_pts.shape[0])
    if key in INTERP_CACHE:
        return INTERP_CACHE[key]

    # Try loading from disk (survives container restarts)
    disk_path = _interp_cache_path(key, method)
    interp = _load_interp_from_disk(disk_path, method)
    if interp is not None:
        INTERP_CACHE[key] = interp
        return interp

    # Build from scratch and persist to disk
    logger.info("Building %s interpolator from scratch (will cache to disk)", method)
    if method == "linear":
        interp = _PrecomputedLinearInterpolator(pts_src, tgt_pts)
    elif method == "nearest":
        interp = _PrecomputedNearestInterpolator(pts_src, tgt_pts)
    else:
        return None
    INTERP_CACHE[key] = interp
    _save_interp_to_disk(disk_path, interp, method)
    return interp


def compute_mercator_grid_bounds(lon: np.ndarray, lat: np.ndarray) -> Tuple[float, float, float, float]:
    """Compute bounding box in Web-Mercator meters (minx,miny,maxx,maxy) for given lon/lat arrays."""
    if Transformer is None:
        raise RuntimeError("pyproj.Transformer is required but not installed")
    transformer = Transformer.from_crs("EPSG:4326", "EPSG:3857", always_xy=True)
    lon_flat = np.array([np.nanmin(lon), np.nanmax(lon)])
    lat_flat = np.array([np.nanmin(lat), np.nanmax(lat)])
    xs, ys = transformer.transform(lon_flat, lat_flat)
    minx, maxx = min(xs), max(xs)
    miny, maxy = min(ys), max(ys)
    return float(minx), float(miny), float(maxx), float(maxy)


def build_target_grid(minx: float, miny: float, maxx: float, maxy: float, max_dim: int = 2048) -> Tuple[np.ndarray, np.ndarray, int, int]:
    """Create target Web-Mercator grid coordinates (xs, ys mesh) and return also width, height.

    Preserves aspect ratio and keeps the largest dimension <= max_dim.
    Returns arrays of x (width) and y (height) coordinates (2D meshgrid) and (width, height).
    """
    width_m = maxx - minx
    height_m = maxy - miny
    if width_m <= 0 or height_m <= 0:
        raise ValueError("Invalid mercator bounds")

    # Compute target pixel sizes preserving aspect ratio
    if width_m >= height_m:
        w = max_dim
        h = max(1, int(round((height_m / width_m) * max_dim)))
    else:
        h = max_dim
        w = max(1, int(round((width_m / height_m) * max_dim)))

    xs = np.linspace(minx, maxx, w)
    ys = np.linspace(maxy, miny, h)  # top-to-bottom (y decreases)
    xx, yy = np.meshgrid(xs, ys)
    return xx, yy, w, h


def _render_tile_core(
    lon_src: np.ndarray,
    lat_src: np.ndarray,
    values: np.ndarray,
    valid_mask: np.ndarray,
    xx_merc: np.ndarray,
    yy_merc: np.ndarray,
    w: int,
    h: int,
    vmin: Optional[float],
    vmax: Optional[float],
    erddap_min: Optional[float],
    erddap_max: Optional[float],
    method: str,
    clip: Optional[Tuple[float, float]],
    pack_precision: float,
    out_png: str,
) -> None:
    """Interpolate a source-grid `values`/`valid_mask` pair onto the target
    Web-Mercator grid and write the packed WebP. Shared by the NC-sourced
    (`_process_task`) and ClickHouse-sourced (`render_tile_from_db`) paths —
    both just differ in how they build `values`/`valid_mask`."""
    valid_count = int(np.sum(valid_mask))
    if valid_count == 0:
        interp = np.full_like(xx_merc, np.nan, dtype=float)
        mask_tgt_bool = np.zeros_like(interp, dtype=bool)
    else:
        # Build source coordinate mask to exclude NaN lon/lats
        coord_valid = np.isfinite(lon_src.ravel()) & np.isfinite(lat_src.ravel())
        pts_src_full = np.column_stack((lon_src.ravel(), lat_src.ravel()))[coord_valid]

        # Align source-valid flags with coord_valid entries
        src_valid_flat = valid_mask.ravel()[coord_valid]

        # Transform target mercator grid to lon/lat for interpolation
        if Transformer is None:
            raise RuntimeError("pyproj is required")
        transformer = Transformer.from_crs("EPSG:3857", "EPSG:4326", always_xy=True)
        tgt_lon, tgt_lat = transformer.transform(xx_merc.ravel(), yy_merc.ravel())
        tgt_pts = np.column_stack((tgt_lon, tgt_lat))

        grid_sig = (
            lon_src.shape,
            float(np.nanmin(lon_src)),
            float(np.nanmax(lon_src)),
            float(np.nanmin(lat_src)),
            float(np.nanmax(lat_src)),
            int(w),
            int(h),
        )
        interp_engine = _get_interpolator(method, pts_src_full, tgt_pts, grid_sig)

        # Interpolate mask using nearest-neighbor to avoid blurry boundaries that create black borders
        # (even though data is interpolated with linear/cubic, the mask must be discrete to maintain crisp alpha edges)
        # Use the cached nearest interpolator (same cache key as data but method='nearest') so the
        # KD-tree + precomputed query indices are only built once and reused on every subsequent call.
        mask_src_f = src_valid_flat.astype(float)
        try:
            mask_engine = _get_interpolator('nearest', pts_src_full, tgt_pts, grid_sig)
            if mask_engine is not None:
                mask_tgt_flat = mask_engine.apply(mask_src_f)
            else:
                mask_tgt_flat = griddata(pts_src_full, mask_src_f, tgt_pts, method='nearest', fill_value=0.0)
            mask_tgt_flat = np.nan_to_num(mask_tgt_flat, nan=0.0)
            mask_tgt_bool = (mask_tgt_flat.reshape(xx_merc.shape) >= 0.5)
        except Exception:
            mask_tgt_bool = np.zeros_like(xx_merc, dtype=bool)

        # Interpolate data using only valid source points (and coords that are finite)
        vals_full = values.ravel()[coord_valid].astype(float)
        vals_full[~src_valid_flat] = np.nan
        vals_valid = vals_full[src_valid_flat]
        try:
            if interp_engine is not None:
                interp_flat = interp_engine.apply(vals_full)
            else:
                pts_valid = pts_src_full[src_valid_flat]
                interp_flat = griddata(pts_valid, vals_valid, tgt_pts, method=method, fill_value=np.nan)
            interp = interp_flat.reshape(xx_merc.shape)
        except Exception:
            interp = np.full_like(xx_merc, np.nan, dtype=float)

        # If mask interpolation produced nothing, fallback to marking finite interpolated values as valid
        if not mask_tgt_bool.any():
            mask_tgt_bool = np.isfinite(interp)

        # Apply interpolated mask: mark anything coming from invalid source as NaN
        interp[~mask_tgt_bool] = np.nan

    # compute vmin/vmax if not provided
    if vmin is None or vmax is None:
        fin = np.isfinite(interp)
        if fin.sum() == 0:
            vmin_local, vmax_local = 0.0, 1.0
        else:
            nonzero = fin & (interp != 0)
            if nonzero.sum() > 0:
                vmin_local = float(np.nanmin(interp[nonzero]))
            else:
                vmin_local = float(np.nanmin(interp[fin]))
            vmax_local = float(np.nanmax(interp[fin]))
    else:
        vmin_local, vmax_local = vmin, vmax

    gray = scale_to_uint8(interp, vmin_local, vmax_local, clip_percentile=clip)
    # Derive alpha directly from interpolated data to avoid boundary artifacts
    alpha = np.where(np.isnan(interp) | (interp == 0), 0, 255).astype(np.uint8)

    # Apply erddap-provided absolute min/max caps to the interpolated values before packing to RGB.
    # Leave NaNs untouched (they will remain transparent in alpha).
    if erddap_min is not None or erddap_max is not None:
        interp_capped = cap_to_range(interp, erddap_min, erddap_max)
    else:
        interp_capped = interp

    os.makedirs(os.path.dirname(out_png), exist_ok=True)
    # Pack values into RGB channels at fixed precision using base=0.0.
    # Use the capped array (if applicable) so values outside absolute bounds are clipped prior to packing.
    write_png_packed(interp_capped, alpha, out_png, precision=pack_precision, base=0.0)


def _process_task(task: Tuple) -> Tuple[str, str]:
    """Worker function executed in a separate process.

    Returns (path_of_written_png, t_str) where t_str is the folder (time) string.
    """
    (
        ds_data_path,
        varname,
        t_idx,
        t_str,
        d_idx,
        d_val,
        vmin,
        vmax,
        erddap_min,
        erddap_max,
        minx,
        miny,
        maxx,
        maxy,
        w,
        h,
        method,
        clip,
        verbose,
        pack_precision,
        *_extra,
    ) = task
    image_root_override = _extra[0] if _extra else None
    depth_image_override = _extra[1] if len(_extra) > 1 else None

    # Open dataset in worker process
    ds_data = xr.open_dataset(ds_data_path)

    # Load curvilinear grid from DB (no fallback). This will raise if DB not available.
    # get_grid_from_db logs a message only on the first load per process to avoid repeated DB hits.
    lon_src, lat_src = get_grid_from_db('grid_SSC')

    # build mercator grid in worker to avoid large pickled arrays
    xs = np.linspace(minx, maxx, int(w))
    ys = np.linspace(maxy, miny, int(h))
    xx_merc, yy_merc = np.meshgrid(xs, ys)

    # find time/depth dims locally
    time_dim = None
    depth_dim = None
    for d in ds_data[varname].dims:
        ld = d.lower()
        if "time" in ld and time_dim is None:
            time_dim = d
        if any(k in ld for k in ("depth", "lev", "z", "deptht")) and depth_dim is None:
            depth_dim = d

    sel = {time_dim: int(t_idx)}
    if depth_dim is not None and d_idx is not None:
        sel[depth_dim] = int(d_idx)

    tslice = ds_data[varname].isel(sel).values
    # SSC NetCDF slices are (gridY, gridX); get_grid_from_db's lon/lat are
    # (gridX, gridY). Flattening both without aligning scatters every value
    # onto the wrong cell (sparse diagonal stripes on the map).
    transpose = tslice.shape != lon_src.shape and tslice.shape == lon_src.shape[::-1]
    if transpose:
        tslice = tslice.T

    # Build a valid-data mask from the file (prefer an explicit mask variable if present)
    tslice_vals = tslice.astype(float)

    mask_slice = None
    mask_candidates = [f"{varname}_mask", f"{varname}_valid", f"{varname}_flag", "mask"]
    for m in mask_candidates:
        if m in ds_data:
            try:
                ms = ds_data[m].isel(sel).values
                if transpose:
                    ms = ms.T
                if ms.shape == tslice_vals.shape:
                    mask_slice = ms
                    break
            except Exception:
                pass

    if mask_slice is not None:
        # normalize mask to boolean: non-zero/True and finite means valid
        if mask_slice.dtype == bool:
            src_valid = mask_slice.astype(bool)
        else:
            src_valid = (mask_slice != 0) & np.isfinite(mask_slice)
    else:
        # fallback: use _FillValue / missing_value attrs, or NaN/finite test
        fill = None
        try:
            fill = ds_data[varname].attrs.get('_FillValue') or ds_data[varname].attrs.get('missing_value')
        except Exception:
            fill = None
        if fill is not None:
            try:
                fv = float(fill)
                src_valid = np.isfinite(tslice_vals) & (~np.isclose(tslice_vals, fv)) & (tslice_vals != 0)
            except Exception:
                src_valid = np.isfinite(tslice_vals) & (tslice_vals != 0)
        else:
            # treat extreme sentinel values as invalid (defensive)
            src_valid = np.isfinite(tslice_vals) & (np.abs(tslice_vals) < 1e29) & (tslice_vals != 0)

    # If no valid source points, produce entirely transparent output.
    # Handle pathological case: fill==0 marking nearly all points invalid -> relax to finite-only
    total_points = tslice_vals.size
    valid_count = int(np.sum(src_valid))
    if valid_count > 0 and src_valid.sum() < max(1, int(0.01 * total_points)):
        src_valid = np.isfinite(tslice_vals) & (tslice_vals != 0)

    # filename and folder per user request: /opt/data/png/{var}/{datetime}/{depth}.png
    image_root = image_root_override or os.getenv('IMAGE_ROOT', '/opt/data/image')
    png_dir = os.path.join(image_root, varname, t_str)

    if d_val is None:
        fname = 'time.webp'
    elif depth_image_override is not None:
        fname = f"{depth_image_override}.webp"
    elif float(d_val) == -1.0:
        fname = 'bottom.webp'
    else:
        # round depth to 1 decimal and format like 0p5, 18p0, etc.
        depth_round = round(float(d_val), 1)
        depth_s = f"{depth_round:.1f}".replace('.', 'p').replace('-', 'm')
        fname = f"{depth_s}.webp"

    out_png = os.path.join(png_dir, fname)

    # NetCDF slices are (gridY, gridX), but a grid cache built from grid_SSC is
    # (gridX, gridY) — the orientation render_tile_from_db relies on — so match it.
    if tslice_vals.shape != lon_src.shape and tslice_vals.shape == lon_src.shape[::-1]:
        tslice_vals, src_valid = tslice_vals.T, src_valid.T

    _render_tile_core(
        lon_src, lat_src, tslice_vals, src_valid, xx_merc, yy_merc, w, h,
        vmin, vmax, erddap_min, erddap_max, method, clip, pack_precision, out_png,
    )
    # per-datetime sidecar files are not written anymore; we use the per-variable meta.json
    # for bounds and packing metadata instead (fixed vmin/vmax and fixed bounds apply).
    if verbose:
        if d_val is None:
            print(f"Wrote (worker): {out_png}")
        else:
            print(f"Wrote (worker): {out_png} (depth={d_val})")

    ds_data.close()

    return out_png, t_str


# ---- ClickHouse-sourced tile generation (on-demand, no NC file involved) -----

def _value_query_for_bin_mode(
    variable: str, bin_mode: str,
    data_table: str = 'SalishSeaCast_hourly', daily_table: str = 'SalishSeaCast_daily',
) -> Tuple[str, dict]:
    """Return (sql, base_params) selecting (gridX, gridY, value) for one date/depth.

    Caller fills in the `depth` param and whichever of `t`/`day`/`month` the
    bin_mode needs. A 0.05 tolerance on depth avoids float32 storage
    round-trip mismatches against the exact sigma-level values in
    shared/variable_config.yml's `depths` list (levels are spaced >=1.0m
    apart, so this can't collide between levels).
    """
    if bin_mode == 'hourly':
        sql = (
            f"SELECT gridX, gridY, {variable} AS value FROM {data_table} "
            f"WHERE time = %(t)s AND abs(depth - %(depth)s) < 0.05"
        )
    elif bin_mode == 'daily':
        sql = (
            f"SELECT gridX, gridY, {variable}_mean AS value FROM {daily_table} "
            f"WHERE time = toDate(%(day)s) AND abs(depth - %(depth)s) < 0.05"
        )
    elif bin_mode == 'monthly':
        sql = (
            f"SELECT gridX, gridY, avg({variable}_mean) AS value FROM {daily_table} "
            f"WHERE toStartOfMonth(time) = toDate(%(month)s) AND abs(depth - %(depth)s) < 0.05 "
            f"GROUP BY gridX, gridY"
        )
    else:
        raise ValueError(f"Unsupported bin_mode '{bin_mode}'. Supported: hourly, daily, monthly.")
    return sql, {}


def render_tile_from_db(
    *,
    variable: str,
    bin_mode: str,
    time_param,
    depth: float,
    depth_label: str,
    dt_folder: str,
    image_root: Optional[str] = None,
    max_dim: int = 2048,
    method: str = "linear",
    clip_percentile: Optional[Tuple[float, float]] = None,
    source: str = 'SalishSeaCast',
) -> Optional[str]:
    """Render one variable/depth/date WebP tile straight from ClickHouse (no NC
    file involved) — the on-demand counterpart to process_variable/_process_task
    for dates the pipeline hasn't (or will never) pre-render.

    `time_param` is a `datetime.date`/`datetime.datetime` for hourly/daily and
    the first-of-month `date` for monthly, matching `_value_query_for_bin_mode`'s
    param names. Returns the written path, or None if there's no data at all
    for this variable/date/depth (caller should treat that as a 404, not an
    error).
    """
    src_cfg = get_source(source)
    lon_src, lat_src = get_grid_from_db(src_cfg['grid_table'])
    row_pos, col_pos, nrows, ncols = get_grid_index_maps(src_cfg['grid_table'])

    sql, _ = _value_query_for_bin_mode(
        variable, bin_mode, src_cfg['data_table'], src_cfg['daily_table'],
    )
    params = {'depth': float(depth)}
    if bin_mode == 'hourly':
        params['t'] = time_param
    elif bin_mode == 'daily':
        params['day'] = time_param.isoformat() if hasattr(time_param, 'isoformat') else str(time_param)
    else:
        params['month'] = time_param.isoformat() if hasattr(time_param, 'isoformat') else str(time_param)

    client = _get_ch_client()
    try:
        rows = client.query(sql, parameters=params).result_rows
    finally:
        client.close()

    values = np.full((nrows, ncols), np.nan, dtype=float)
    for grid_x, grid_y, value in rows:
        if value is None:
            continue
        i = row_pos.get(grid_x)
        j = col_pos.get(grid_y)
        if i is not None and j is not None:
            values[i, j] = float(value)
    valid_mask = np.isfinite(values)

    if not valid_mask.any():
        return None

    image_root = image_root or os.getenv('IMAGE_ROOT', '/opt/data/image')
    out_png = os.path.join(image_root, variable, dt_folder, f"{depth_label}.webp")
    render_values(lon_src, lat_src, values, valid_mask, variable, out_png,
                  max_dim=max_dim, method=method, clip_percentile=clip_percentile)
    return out_png


def render_values(
    lon_src: np.ndarray,
    lat_src: np.ndarray,
    values: np.ndarray,
    valid_mask: np.ndarray,
    variable: str,
    out_png: str,
    *,
    max_dim: int = 2048,
    method: str = "linear",
    clip_percentile: Optional[Tuple[float, float]] = None,
) -> None:
    """Render an in-memory source-grid field (lon/lat/values all the same
    shape) to a packed WebP at `out_png`, scaled/capped by the variable's
    variable_config.yml bounds and precision. Written to a temp name and
    renamed into place, so a tile being re-rendered (a newer forecast run)
    is never served half-written."""
    minx, miny, maxx, maxy = compute_mercator_grid_bounds(lon_src, lat_src)
    xx_merc, yy_merc, w, h = build_target_grid(minx, miny, maxx, maxy, max_dim=max_dim)

    var_cfg = load_variable_config().get('variables', {}).get(variable) or {}
    erddap_min = var_cfg.get('colormapMin')
    erddap_max = var_cfg.get('colormapMax')
    pack_precision = var_cfg.get('precision', 0.1)

    tmp_png = f"{out_png}.tmp-{os.getpid()}.webp"
    _render_tile_core(
        lon_src, lat_src, values, valid_mask, xx_merc, yy_merc, w, h,
        erddap_min, erddap_max, erddap_min, erddap_max, method, clip_percentile,
        pack_precision, tmp_png,
    )
    os.replace(tmp_png, out_png)


def scale_to_uint8(arr: np.ndarray, vmin: float, vmax: float, clip_percentile: Optional[Tuple[float, float]] = None) -> np.ndarray:
    """Scale a 2D array to uint8 grayscale 0..255. NaNs -> 0 (we'll set alpha separately).

    If clip_percentile is (pmin, pmax) then clip to those percentiles first.
    """
    a = np.array(arr, dtype=float)
    if clip_percentile is not None:
        pmin, pmax = clip_percentile
        lo = np.nanpercentile(a, pmin)
        hi = np.nanpercentile(a, pmax)
        vmin = float(lo)
        vmax = float(hi)

    if vmin >= vmax:
        # flat field -> constant mid-gray
        out = np.full(a.shape, 127, dtype=np.uint8)
        out[np.isnan(a)] = 0
        return out

    norm = (a - vmin) / (vmax - vmin)
    norm = np.clip(norm, 0.0, 1.0)
    # Replace NaNs/inf before casting to avoid warnings
    norm = np.nan_to_num(norm, nan=0.0, posinf=1.0, neginf=0.0)
    out = (norm * 255.0).astype(np.uint8)
    out[np.isnan(a)] = 0
    return out


def cap_to_range(arr: np.ndarray, vmin: Optional[float], vmax: Optional[float]) -> np.ndarray:
    """Return a copy of `arr` with values capped to [vmin, vmax].

    - Values that are NaN are left untouched.
    - If vmin or vmax is None, that bound is ignored.

    Special behavior: when `vmax` is provided, values above `vmax` will be
    capped to the largest finite value in the array that is <= `vmax` if any
    such value exists; otherwise they are capped to `vmax`. This preserves
    discrete step-like value behavior in some datasets (see tests).
    """
    a = np.array(arr, dtype=float, copy=True)
    fin = np.isfinite(a)
    if vmin is not None:
        mask = fin & (a < float(vmin))
        if mask.any():
            a[mask] = float(vmin)
    if vmax is not None:
        mask = fin & (a > float(vmax))
        if mask.any():
            # If vmin is None (partial bound provided) prefer capping to the
            # largest existing value <= vmax (if any). If vmin is provided then
            # treat vmax as an explicit numeric clamp.
            if vmin is None:
                candidates = a[fin & (a <= float(vmax))]
                if candidates.size > 0:
                    cap_value = float(np.max(candidates))
                else:
                    cap_value = float(vmax)
            else:
                cap_value = float(vmax)
            a[mask] = cap_value
    return a


def write_png_packed(float_arr: np.ndarray, alpha_mask: np.ndarray, outpath: str, precision: float = 0.1, base: float = 0.0) -> None:
    """Pack float values into RGB channels using fixed-point quantization (WebP lossless).

    - precision: the smallest distinguishable unit (e.g., 0.1)
    - base: the value that maps to 0 in packed representation (quant = round((val-base)/precision))

    Quantized integers are clamped to [0, 2^24-1] and split into R,G,B bytes (big-endian).
    Alpha channel is preserved as provided (0..255 uint8).
    """
    h, w = float_arr.shape
    # quantize. NaN cells (land/masked) would warn on the int64 cast below;
    # they're overwritten to 0 immediately after anyway, so mask them first.
    with np.errstate(invalid='ignore'):
        q = np.rint((float_arr - base) / float(precision)).astype(np.int64)
    q = np.where(np.isnan(float_arr), 0, q)
    q = np.clip(q, 0, 2 ** 24 - 1).astype(np.int64)

    r = ((q >> 16) & 255).astype(np.uint8)
    g = ((q >> 8) & 255).astype(np.uint8)
    b = (q & 255).astype(np.uint8)

    rgba = np.zeros((h, w, 4), dtype=np.uint8)
    rgba[..., 0] = r
    rgba[..., 1] = g
    rgba[..., 2] = b
    rgba[..., 3] = alpha_mask

    img = Image.fromarray(rgba, mode="RGBA")
    img.save(outpath, 'WEBP', lossless=True)


def process_variable(
    ds_data_path: str,
    depth_indices: list[int],
    varname: str,
    max_dim: int = 2048,
    method: str = "linear",
    clip_percentile: Optional[Tuple[float, float]] = None,
    global_scale: bool = True,
    verbose: bool = True,
    workers: int = 1,
    pack_precision: float = 0.1,
    depth_images: Optional[list[str]] = None,
):
    # Load curvilinear grid from DB table 'grid'. Fail hard if unavailable.
    lon_src, lat_src = get_grid_from_db('grid_SSC')
    # get_grid_from_db logs a message only on the first load per process to avoid repeated DB hits.

    # Open ds_data and compute mercator bounds
    ds_data = xr.open_dataset(ds_data_path)

    # Mercator bounds
    minx, miny, maxx, maxy = compute_mercator_grid_bounds(lon_src, lat_src)
    xx_merc, yy_merc, w, h = build_target_grid(minx, miny, maxx, maxy, max_dim=max_dim)

    if verbose:
        print(f"Target grid size: {w}x{h} (max_dim={max_dim})")

    # Fetch min/max from shared/variable_config.yml (pre-computed, no file scanning needed)
    vmin = None
    vmax = None
    erddap_min = None
    erddap_max = None
    try:
        var_cfg = load_variable_config().get('variables', {}).get(varname)
        if var_cfg:
            erddap_min = var_cfg.get('colormapMin')
            erddap_max = var_cfg.get('colormapMax')
            if global_scale:
                vmin, vmax = erddap_min, erddap_max
                if verbose:
                    print(f"Global scale for {varname}: using variable_config min/max: vmin={vmin}, vmax={vmax}")
    except Exception:
        # Don't fail if the config is unavailable; just proceed without bounds
        if verbose:
            print(f"Warning: Could not fetch min/max from variable_config for {varname}")

    # compute overall bounds for the variable (don't write meta.json yet - wait until we know time/depth info)
    if Transformer is None:
        raise RuntimeError("pyproj.Transformer is required but not installed")
    tmerc2ll = Transformer.from_crs("EPSG:3857", "EPSG:4326", always_xy=True)
    corners_x = [xx_merc[0, 0], xx_merc[0, -1], xx_merc[-1, -1], xx_merc[-1, 0]]
    corners_y = [yy_merc[0, 0], yy_merc[0, -1], yy_merc[-1, -1], yy_merc[-1, 0]]
    lons, lats = tmerc2ll.transform(corners_x, corners_y)
    lonmin, lonmax = float(np.min(lons)), float(np.max(lons))
    latmin, latmax = float(np.min(lats)), float(np.max(lats))

    # meta.json will be written after we have the time/depth details
    meta = { 'bounds': [lonmin, latmin, lonmax, latmax], 'vmin': vmin, 'vmax': vmax }
    # Include packing metadata (precision and base) so consumers know the packing format
    meta['packed'] = {'precision': float(pack_precision), 'base': 0.0}

    time_dim = None
    depth_dim = None
    for d in ds_data[varname].dims:
        ld = d.lower()
        if "time" in ld and time_dim is None:
            time_dim = d
        if any(k in ld for k in ("depth", "lev", "z", "deptht")) and depth_dim is None:
            depth_dim = d

    if time_dim is None:
        raise ValueError("Could not find time dimension for variable")

    times = ds_data[time_dim].values
    
    depths = ds_data[depth_dim].values

    # Write per-variable meta.json into IMAGE_ROOT/<var>/meta.json so the API can serve it
    image_root = os.getenv('IMAGE_ROOT', '/opt/data/image')
    out_var_dir = os.path.join(image_root, varname)
    os.makedirs(out_var_dir, exist_ok=True)
    with open(os.path.join(out_var_dir, 'meta.json'), 'w') as fh:
        json.dump(meta, fh)

    # Prepare task list (time x depth) to be executed either locally or in parallel workers
    tasks = []
    tstr_to_iso = {}
    for idx, tval in enumerate(times):
        tstr = np.datetime_as_string(tval, unit="s").replace(":", "")
        t_iso = str(np.datetime_as_string(tval, unit="s"))
        tstr_to_iso[str(tstr)] = t_iso

        for di, didx in enumerate(depth_indices):
            # prepare vmin/vmax to send to worker if using global scale; else pass None
            send_vmin = vmin if global_scale else None
            send_vmax = vmax if global_scale else None
            
            depth = depths[int(didx)]
            depth_image = depth_images[di] if depth_images and di < len(depth_images) else None

            # include any absolute min/max stored in fields for this variable
            tasks.append((
                ds_data_path,
                varname,
                int(idx),
                str(tstr),
                didx,
                depth,
                send_vmin,
                send_vmax,
                erddap_min,
                erddap_max,
                float(minx),
                float(miny),
                float(maxx),
                float(maxy),
                int(w),
                int(h),
                method,
                clip_percentile,
                verbose,
                pack_precision,
                None,         # image_root_override (reserved)
                depth_image,  # depth_image string for output filename
            ))

    processed_tstrs = set()
    if workers <= 1:
        # run sequentially in-process (use same worker fn)
        for task in tasks:
            try:
                out = _process_task(task)
            except Exception as exc:
                if verbose:
                    print(f"Task failed: {exc}")
            else:
                # out is (out_png, t_str)
                if isinstance(out, tuple) and len(out) >= 2:
                    processed_tstrs.add(out[1])
    else:
        total = len(tasks)
        if total == 0:
            ds_data.close()
            return []
        if verbose:
            print(f"Dispatching {total} tasks to {workers} workers...")
        with ProcessPoolExecutor(max_workers=workers) as ex:
            futures = {ex.submit(_process_task, t): t for t in tasks}
            if tqdm:
                futures_iter = tqdm(as_completed(futures), total=len(futures), desc=f"{varname}")
            else:
                futures_iter = as_completed(futures)

            for fut in futures_iter:
                try:
                    out = fut.result()
                except Exception as exc:
                    # log and continue
                    print(f"Task failed: {exc}")
                else:
                    if verbose:
                        print(f"Completed: {out}")
                    if isinstance(out, tuple) and len(out) >= 2:
                        processed_tstrs.add(out[1])
    ds_data.close()

    # return ISO-format datetimes for all successfully processed time folders
    processed_iso = [tstr_to_iso[t] for t in sorted(processed_tstrs)]
    return processed_iso


def parse_args(argv: Optional[list[str]] = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Regrid NetCDF variables to Web-Mercator PNG tiles")
    p.add_argument("--data", required=True, help="Path to ds_data NetCDF (contains variables with gridY/gridX + time)")
    p.add_argument("--vars", default=None, help="Comma-separated variable names to process (default: all variables in ds_data)")
    p.add_argument("--max-dim", type=int, default=2048, help="Maximum pixel dimension for output (preserves aspect ratio)")
    p.add_argument("--interp", choices=["linear", "nearest", "cubic"], default="linear", help="Interpolation method")
    p.add_argument("--clip-pct", default=None, help="Clip percentiles e.g. 1,99 for contrast stretching (optional)")
    p.add_argument("--no-global-scale", action="store_true", help="Disable global per-variable scaling (use per-image) ")
    p.add_argument("--workers", type=int, default=None, help="Number of parallel worker processes to use (default: cpu_count()-1)")
    p.add_argument("--precision", type=float, default=0.1, help="Precision for PNG packing (default: 0.1)")
    p.add_argument("--depth-indices", required=True, help="Comma-separated depth indices to process.")
    p.add_argument("--depth-images", default=None, help="Comma-separated depth image strings parallel to --depth-indices (used as output filename stem, e.g. '0.5,surface,bottom').")
    p.add_argument("--quiet", action="store_true", help="Less verbose")
    return p.parse_args(argv)


def main(argv: Optional[list[str]] = None) -> list[int]:
    args = parse_args(argv)
    varnames = None
    if args.vars:
        varnames = [v.strip() for v in args.vars.split(",") if v.strip()]

    clip = None
    if args.clip_pct:
        try:
            pmin, pmax = [float(x.strip()) for x in args.clip_pct.split(",")]
            clip = (pmin, pmax)
        except Exception:
            raise SystemExit("Invalid --clip-pct value; use format e.g. 1,99")

    ds_data = xr.open_dataset(args.data)
    all_vars = list(ds_data.data_vars.keys())
    ds_data.close()

    if varnames is None:
        varnames = all_vars

    # determine workers
    if args.workers is None:
        workers = max(1, multiprocessing.cpu_count() - 1)
    else:
        workers = max(1, int(args.workers))

    depth_images = None
    if args.depth_images:
        depth_images = [s.strip() for s in args.depth_images.split(",")]

    all_processed = []
    for var in varnames:
        print(f"Processing variable: {var} (workers={workers})")
        processed = process_variable(
            args.data,
            [int(d) for d in args.depth_indices.split(",") if d.strip().isdigit()],
            var,
            max_dim=args.max_dim,
            method=args.interp,
            clip_percentile=clip,
            global_scale=not args.no_global_scale,
            verbose=not args.quiet,
            workers=workers,
            pack_precision=args.precision,
            depth_images=depth_images,
        )
        if processed:
            all_processed.extend(processed)

    return all_processed


if __name__ == "__main__":
    raise SystemExit(main())
