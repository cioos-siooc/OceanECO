"""
onc_casts_to_ch.py

Ocean Networks Canada's Community Fishers CTD casts (ONC's Cast Data Map) →
ClickHouse `ship_casts` + `ship_cast_values`, beside the DFO IOS casts
(ios_casts_to_ch.py), so the cast layer, /casts, /castProfile and /obsArea
serve them unchanged. No region limit: the program also casts in the Arctic.

ONC stores each cast as its own CTD deployment at a `CF*` station, and the
deployment's begin–end window is the downcast. A run lists every such
deployment, skips casts already stored, and reads each new one's CTD, oxygen
sensor and fluorometer over that window at full rate (~6 Hz, QC "clean":
failed samples come back NaN).

Binning (`bin_profile`): each series is paired with the CTD's depth at its
sample times; samples shallower than the deepest depth reached so far (less
HEAVE_TOLERANCE) are the instrument riding back up on the swell into water it
already stirred, and are dropped; the rest are averaged in 1 m bins centred on
whole metres, keeping bins with at least MIN_SAMPLES samples. Raw samples stay
at ONC.

Oxygen: `oxygen_corrected` (mL/L) when the sensor has it, else
`oxygen_saturation` (%) × solubility at the bin's binned T and S (TEOS-10
O2sol, µmol/kg) × a nominal 1.025 kg/L, as the IOS casts convert µmol/kg.
`oxygen_uncorrected` (no salinity compensation) is never used.

Usage
-----
    uv run python onc_casts_to_ch.py               # new casts (scheduled run)
    uv run python onc_casts_to_ch.py --all         # backfill every cast
    uv run python onc_casts_to_ch.py --all --since 2024 --until 2024 --force
"""

from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

import gsw
import numpy as np

from ch_helpers import get_ch_client
from ios_casts_to_ch import GROSS_RANGE, store
from onc_to_ch import ONC_NOT_DEPLOYED, onc

DATASET = "ONC_Casts"
AREA = "ONC Community Fishers"
STATION_PREFIX = "CF"
MAX_CAST_SECONDS = 3 * 3600   # a longer CF deployment isn't one cast
HEAVE_TOLERANCE = 0.1         # m
MIN_SAMPLES = 2
# A scheduled run looks at casts from this long before the latest stored one,
# as boats upload their casts when back in port.
# shortcut: a cast uploaded later than this is only picked up by `--all`; run it now and then.
RECENT_DAYS = 60
WORKERS = 4                   # parallel ONC requests; ClickHouse writes stay on the main thread
BATCH_CASTS = 200
ML_PER_L = 44.66              # mL/L O2 → µmol/L
KG_PER_L = 1.025              # nominal seawater density for µmol/kg → µmol/L

# (device category, ONC sensorCategoryCode) → registry variable, factor.
DIRECT = {
    ("CTD", "temperature"): ("temperature", 1.0),
    ("CTD", "salinity"): ("salinity", 1.0),
    ("OXYSENSOR", "oxygen_corrected"): ("dissolved_oxygen", ML_PER_L),
    ("FLUOROMETER", "chlorophyll"): ("chlorophyll", 1.0),  # µg/L = mg/m³
}
CATEGORIES = ("CTD", "OXYSENSOR", "FLUOROMETER")


# ── ONC ───────────────────────────────────────────────────────────────────────

def _utc(s: str) -> datetime:
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


def catalog(since: int | None = None, until: int | None = None) -> list[dict]:
    """Every Community Fishers cast: one CTD deployment each, with a position
    and an end, at most MAX_CAST_SECONDS long."""
    names = {loc["locationCode"]: loc["locationName"]
             for loc in onc.getLocations({"deviceCategoryCode": "CTD"})}
    casts = []
    for d in onc.getDeployments({"deviceCategoryCode": "CTD"}):
        code = d.get("locationCode") or ""
        if not code.startswith(STATION_PREFIX) or not d.get("end") or d.get("lat") is None or d.get("lon") is None:
            continue
        begin, end = _utc(d["begin"]), _utc(d["end"])
        if not 0 < (end - begin).total_seconds() <= MAX_CAST_SECONDS:
            continue
        if (since and begin.year < since) or (until and begin.year > until):
            continue
        casts.append({
            "cast_id": f"onc/{code}/{d['begin']}", "location": code, "begin": d["begin"], "end": d["end"],
            "time": begin, "latitude": float(d["lat"]), "longitude": float(d["lon"]),
            "mission_id": names.get(code, code),
        })
    return casts


def fetch(cast: dict, category: str) -> dict[str, tuple[np.ndarray, np.ndarray]]:
    """{sensorCategoryCode: (epoch seconds, values)} for one device category
    over the cast's window; empty when no such device was on the cast."""
    try:
        data = onc.getScalardataByLocation({
            "locationCode": cast["location"], "deviceCategoryCode": category,
            "dateFrom": cast["begin"], "dateTo": cast["end"], "qualityControl": "clean",
        }, allPages=True)
    except Exception as e:
        if ONC_NOT_DEPLOYED in str(e):
            return {}
        raise
    out = {}
    for s in data.get("sensorData") or []:
        times, values = s["data"]["sampleTimes"], s["data"]["values"]
        t = np.array([x.rstrip("Z") for x in times], dtype="datetime64[ms]").astype("int64") / 1000.0
        out[s["sensorCategoryCode"]] = (t, np.array([np.nan if v is None else v for v in values], dtype=float))
    return out


# ── Binning ───────────────────────────────────────────────────────────────────

def depth_at(t: np.ndarray, ctd_t: np.ndarray, ctd_z: np.ndarray) -> np.ndarray:
    """The CTD's depth at each time `t` (linear), NaN outside its samples."""
    ok = np.isfinite(ctd_z)
    if not ok.any():
        return np.full(len(t), np.nan)
    return np.interp(t, ctd_t[ok], ctd_z[ok], left=np.nan, right=np.nan)


def bin_profile(z: np.ndarray, v: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """(bin depths, means) of `v` against depth `z`, both in time order: the
    downcast only (see the module doc), 1 m bins centred on whole metres, bins
    with fewer than MIN_SAMPLES samples left out."""
    ok = np.isfinite(z)
    z, v = z[ok], v[ok]
    if not len(z):
        return np.array([]), np.array([])
    keep = (z >= np.maximum.accumulate(z) - HEAVE_TOLERANCE) & np.isfinite(v)
    b = np.floor(z[keep] + 0.5).astype(int)  # half-up: rint rounds half to even
    vals = v[keep]
    vals, b = vals[b >= 0], b[b >= 0]
    if not len(b):
        return np.array([]), np.array([])
    n = np.bincount(b)
    s = np.bincount(b, weights=vals)
    idx = np.nonzero(n >= MIN_SAMPLES)[0]
    return idx.astype(float), s[idx] / n[idx]


def cast_values(series: dict[tuple[str, str], tuple[np.ndarray, np.ndarray]]) -> dict[str, tuple[np.ndarray, np.ndarray]]:
    """{variable: (depths, values)} binned and in registry units, from
    {(category, code): (time, values)}; needs the CTD's depth."""
    if ("CTD", "depth") not in series:
        return {}
    ctd_t, ctd_z = series[("CTD", "depth")]
    binned = {}
    for key, (var, factor) in DIRECT.items():
        if key in series:
            t, v = series[key]
            z, m = bin_profile(depth_at(t, ctd_t, ctd_z), v)
            if len(z):
                binned[var] = (z, m * factor)
    sat = series.get(("OXYSENSOR", "oxygen_saturation"))
    if "dissolved_oxygen" not in binned and sat and "temperature" in binned and "salinity" in binned:
        z, m = bin_profile(depth_at(sat[0], ctd_t, ctd_z), sat[1])
        zt, tt = binned["temperature"]
        zs, ss = binned["salinity"]
        common = np.intersect1d(np.intersect1d(z, zt), zs)
        if len(common):
            pick = lambda zz, vv: vv[np.searchsorted(zz, common)]
            sol = gsw.O2sol_SP_pt(pick(zs, ss), pick(zt, tt))  # µmol/kg; T ≈ potential T over a cast's depths
            binned["dissolved_oxygen"] = (common, pick(z, m) / 100.0 * sol * KG_PER_L)
    out = {}
    for var, (z, v) in binned.items():
        lo, hi = GROSS_RANGE[var]
        ok = np.isfinite(v) & (v >= lo) & (v <= hi)
        if ok.any():
            out[var] = (z[ok], v[ok])
    return out


def read_cast(cast: dict) -> tuple[dict, list[list]] | None:
    """(ship_casts row, ship_cast_values rows), None when nothing usable."""
    series = {("CTD", code): tv for code, tv in fetch(cast, "CTD").items()}
    if ("CTD", "depth") not in series:
        return None  # restricted by its owner or never uploaded: the other devices would be too
    for cat in CATEGORIES[1:]:
        series.update({(cat, code): tv for code, tv in fetch(cast, cat).items()})
    binned = cast_values(series)
    if not binned:
        return None
    values = [[cast["cast_id"], var, float(z), float(v)] for var, (zs, vs) in binned.items() for z, v in zip(zs, vs)]
    depths = [v[2] for v in values]
    row = {
        "cast_id": cast["cast_id"], "dataset": DATASET, "kind": "ctd", "mission_id": cast["mission_id"],
        "time": cast["time"], "latitude": cast["latitude"], "longitude": cast["longitude"],
        "geographic_area": AREA, "min_depth": min(depths), "max_depth": max(depths),
        "variables": sorted(binned),
    }
    return row, values


# ── Driver ────────────────────────────────────────────────────────────────────

def _read(cast: dict):
    try:
        return cast, read_cast(cast), None
    except Exception as e:
        return cast, None, f"{cast['location']} {cast['begin']}: {e}"


def fetch_and_store(all_casts: bool = False, since: int | None = None, until: int | None = None,
                    force: bool = False, workers: int = WORKERS) -> list[str]:
    """Store new casts (every cast with `all_casts`, re-reading stored ones with
    `force`); returns the errors, so a scheduled run can fail on them."""
    ch_client = get_ch_client()
    casts = catalog(since, until)
    stored = {r[0] for r in ch_client.query(
        "SELECT cast_id FROM ship_casts WHERE dataset = {d:String}", parameters={"d": DATASET}).result_rows}
    if not all_casts and stored:
        latest = ch_client.query("SELECT max(time) FROM ship_casts WHERE dataset = {d:String}",
                                 parameters={"d": DATASET}).first_row[0].replace(tzinfo=timezone.utc)
        casts = [c for c in casts if c["time"] >= latest - timedelta(days=RECENT_DAYS)]
    if not force:
        casts = [c for c in casts if c["cast_id"] not in stored]
    casts.sort(key=lambda c: c["time"])
    print(f"ONC casts: {len(casts)} to read ({len(stored)} stored)")

    errors, n_casts, n_values, empty = [], 0, 0, 0
    with ThreadPoolExecutor(workers) as pool:
        for i in range(0, len(casts), BATCH_CASTS):
            rows, values = [], []
            for cast, got, err in pool.map(_read, casts[i:i + BATCH_CASTS]):
                if err:
                    errors.append(err)
                elif got is None:
                    empty += 1
                else:
                    rows.append(got[0])
                    values += got[1]
            store(ch_client, rows, values, {r["cast_id"] for r in rows} & stored)
            n_casts += len(rows)
            n_values += len(values)
            print(f"  {min(i + BATCH_CASTS, len(casts))}/{len(casts)}: {n_casts} stored, {empty} empty, {len(errors)} failed")
    for e in errors[:20]:
        print(f"  ERROR {e}")
    print(f"ONC casts: {n_casts} cast(s), {n_values} value(s) stored; {empty} empty; {len(errors)} failed")
    return errors


if __name__ == "__main__":
    p = argparse.ArgumentParser(description="ONC Community Fishers casts → ClickHouse ship_casts.")
    p.add_argument("--all", action="store_true", help=f"Every cast, not only those near the latest stored ({RECENT_DAYS} d).")
    p.add_argument("--since", type=int, metavar="YEAR")
    p.add_argument("--until", type=int, metavar="YEAR")
    p.add_argument("--force", action="store_true", help="Re-read casts already stored.")
    p.add_argument("--workers", type=int, default=WORKERS)
    args = p.parse_args()
    errs = fetch_and_store(args.all, args.since, args.until, args.force, args.workers)
    raise SystemExit(1 if errs else 0)
