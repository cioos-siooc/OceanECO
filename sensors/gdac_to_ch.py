"""
gdac_to_ch.py

Fetch US IOOS Glider DAC deployments in our region (UW APL Seagliders on the
La Push line, OOI Coastal Endurance Slocums) into the same tables as C-PROOF's
(`glider_deployments` + `glider_profiles`), so the API and map serve them as is.
C-PROOF is mirrored on the DAC too but comes from its own server (cproof_to_ch.py).

Discovery: the DAC's allDatasets, filtered to ID_PATTERN and to datasets whose
bounding box touches REGION. A deployment's `-delayed` dataset replaces its
real-time one under the same deployment id, unless it covers much less of the
mission (some UW delayed datasets hold only a few weeks of it).

Data: ERDDAP bins each profile to 1 m server-side (orderByMean), which also cuts
OOI's ~4M raw rows per deployment to ~0.8M and gives `/gliderSection` the
uniform depth rows it assumes. Profiles are renumbered in time order. The DAC
data are not QC-screened here either, so cproof_to_ch's gross ranges apply.

Re-fetch: a deployment is replaced wholesale when its dataset id or maxTime
changes. shortcut: a dataset reprocessed without its maxTime moving is missed;
use --force.

Usage
-----
    uv run python gdac_to_ch.py --all                    # backfill, then each update
    uv run python gdac_to_ch.py --deployment sg263-20261202T1825
    uv run python gdac_to_ch.py --deployment … --force
"""

import argparse
import csv
import io
import math
import os
import tempfile
from datetime import datetime, timezone
from urllib.parse import quote

import requests

from ch_helpers import get_ch_client
from cproof_to_ch import (LIVE_WINDOW, VARIABLES as CPROOF_VARIABLES, FetchError,
                          _valid_position, replace_profiles, stored_etag, upsert_deployment)

DAC = "https://gliders.ioos.us/erddap"
# The SalishSeaCast map extent (front/app/config/app.ts MAP_BOUNDS): W, S, E, N.
REGION = (-126.4, 46.85, -121.3, 51.1)
ID_PATTERN = "(ce_|sg|SG)[0-9].*"
PROVIDERS = {"ce_": "OOI Endurance", "sg": "UW APL", "SG": "UW APL"}

# DAC variable → registry id. Oxygen is µmol/kg on the DAC (OOI's
# `dissolved_oxygen`, UW's `oxygen`); the registry's is µmol/L.
VARIABLES = {
    "temperature": "temperature",
    "salinity": "salinity",
    "dissolved_oxygen": "dissolved_oxygen",
    "oxygen": "dissolved_oxygen",
}
GROSS_RANGE = {canonical: rng for canonical, _, rng in CPROOF_VARIABLES.values()}
# Seawater density when a bin has none, for µmol/kg → µmol/L (±1% over 1000–1030).
DEFAULT_DENSITY = 1025.0


# ── Discovery ─────────────────────────────────────────────────────────────────

def _get_csv(url: str, timeout: int = 120) -> list[list[str]]:
    r = requests.get(url, timeout=timeout)
    r.raise_for_status()
    return list(csv.reader(io.StringIO(r.text)))


def _parse_time(s: str) -> datetime | None:
    return datetime.strptime(s, "%Y-%m-%dT%H:%M:%SZ") if s else None


def list_datasets() -> list[dict]:
    w, s, e, n = REGION
    q = (f"datasetID,minTime,maxTime&minLatitude<={n}&maxLatitude>={s}"
         f'&minLongitude<={e}&maxLongitude>={w}&datasetID=~"{ID_PATTERN}"')
    rows = _get_csv(f"{DAC}/tabledap/allDatasets.csv?{quote(q, safe='=&,')}")[2:]  # header, units
    return [{"id": i, "start": _parse_time(t0), "end": _parse_time(t1)} for i, t0, t1 in rows]


def _span(d: dict) -> float:
    return (d["end"] - d["start"]).total_seconds() if d["start"] and d["end"] else 0.0


def pick_variants(datasets: list[dict]) -> list[dict]:
    """One entry per deployment: its delayed dataset if that covers ≥ 90% of
    the real-time one's span, else the real-time one."""
    by_dep: dict[str, dict] = {}
    for d in datasets:
        dep = d["id"].removesuffix("-delayed")
        by_dep.setdefault(dep, {})["delayed" if d["id"] != dep else "realtime"] = d
    out = []
    for dep, v in sorted(by_dep.items()):
        rt, dl = v.get("realtime"), v.get("delayed")
        use = dl if dl and (not rt or _span(dl) >= 0.9 * _span(rt)) else rt
        out.append({"deployment_id": dep, "dataset": use["id"], "end": use["end"],
                    "variant": "delayed" if use is dl else "realtime",
                    "provider": next(p for k, p in PROVIDERS.items() if dep.startswith(k))})
    return out


def dataset_info(dataset: str) -> tuple[dict, dict]:
    """(variable → units, global attributes) from ERDDAP's info page."""
    units, globs = {}, {}
    for row_type, var, attr, _, value in _get_csv(f"{DAC}/info/{dataset}/index.csv")[1:]:
        if row_type == "variable":
            units.setdefault(var, "")
        elif var == "NC_GLOBAL":
            globs[attr] = value
        elif attr == "units":
            units[var] = value
    return units, globs


# ── Parsing ───────────────────────────────────────────────────────────────────

def _f(s: str) -> float:
    return float(s) if s else math.nan


def profile_index(path: str) -> dict:
    """First pass over a binned CSV: {profile_id: (number, (time, lat, lon))},
    numbered in time order. Profiles with a bad fix are left out."""
    fixes = {}
    with open(path, newline="") as f:
        rows = csv.reader(f)
        next(rows), next(rows)
        for pid, t, lat, lon, *_ in rows:
            if pid not in fixes and t:
                fixes[pid] = (_parse_time(t), _f(lat), _f(lon))
    kept = sorted((fix, pid) for pid, fix in fixes.items() if _valid_position(fix[1], fix[2]))
    return {pid: (i, fix) for i, (fix, pid) in enumerate(kept)}


def iter_rows(path: str, deployment_id: str, sources: list[str], index: dict):
    """Second pass: glider_profiles rows, gross-range screened. `sources` are
    the CSV's value columns after depth (density last when oxygen is in it)."""
    with open(path, newline="") as f:
        rows = csv.reader(f)
        next(rows), next(rows)
        for pid, _t, _lat, _lon, depth, *vals in rows:
            if pid not in index:
                continue
            i, fix = index[pid]
            values = dict(zip(sources, map(_f, vals)))
            for src, v in values.items():
                canonical = VARIABLES.get(src)
                if canonical is None or not math.isfinite(v):
                    continue
                if canonical == "dissolved_oxygen":
                    rho = values.get("density", math.nan)
                    v *= (rho if math.isfinite(rho) else DEFAULT_DENSITY) / 1000.0
                lo, hi = GROSS_RANGE[canonical]
                if lo <= v <= hi:
                    yield [deployment_id, i, *fix, canonical, float(depth), v]


# ── Fetch ─────────────────────────────────────────────────────────────────────

def store_deployment(ch_client, entry: dict, force: bool = False) -> bool:
    dep, dataset = entry["deployment_id"], entry["dataset"]
    etag = f"{dataset}|{entry['end']}"
    if not force and stored_etag(ch_client, dep) == etag:
        print(f"{dep}: unchanged")
        return False

    try:
        units, globs = dataset_info(dataset)
    except requests.RequestException as e:
        raise FetchError(f"{dep}: {e}") from e
    sources = []
    for src in VARIABLES:
        if src not in units:
            continue
        if VARIABLES[src] == "dissolved_oxygen" and "kg" not in units[src]:
            print(f"  {dep}: skipping {src}, unexpected units {units[src]!r}")
            continue
        sources.append(src)
    if not sources:
        print(f"{dep}: no variables we store")
        return False
    if any(VARIABLES[s] == "dissolved_oxygen" for s in sources) and "density" in units:
        sources.append("density")

    q = (",".join(["profile_id", "time", "latitude", "longitude", "depth", *sources])
         + '&depth>=0&orderByMean("profile_id,depth/1")')
    url = f"{DAC}/tabledap/{dataset}.csv?{quote(q, safe='=&,')}"
    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, "binned.csv")
        try:
            with requests.get(url, timeout=900, stream=True) as r:
                r.raise_for_status()
                with open(path, "wb") as f:
                    for chunk in r.iter_content(1 << 20):
                        f.write(chunk)
        except requests.RequestException as e:
            raise FetchError(f"{dep}: {e}") from e
        index = profile_index(path)
        replace_profiles(ch_client, dep, iter_rows(path, dep, sources, index))

    fixes = [fix for _, fix in index.values()]
    times = [t for t, _, _ in fixes]
    lats, lons = [la for _, la, _ in fixes], [lo for _, _, lo in fixes]
    epoch = datetime(1970, 1, 1)
    live = entry["variant"] == "realtime" and bool(fixes) and \
        datetime.now(timezone.utc).replace(tzinfo=None) - max(times) < LIVE_WINDOW
    upsert_deployment(ch_client, {
        "deployment_id": dep,
        "glider": dep.split("-")[0],
        "platform_type": globs.get("platform_type", ""),
        "summary": globs.get("summary", ""),
        "station": globs.get("project", ""),
        "start_time": min(times, default=epoch),
        "end_time": max(times, default=epoch),
        "lat_min": min(lats, default=0.0),
        "lat_max": max(lats, default=0.0),
        "lon_min": min(lons, default=0.0),
        "lon_max": max(lons, default=0.0),
        "profiles": len(fixes),
        "file_url": f"{DAC}/tabledap/{dataset}.html",
        "variant": entry["variant"],
        "etag": etag,
        "active": int(live),
        "provider": entry["provider"],
    })
    print(f"{dep} ({entry['variant']}): {len(fixes)} profile(s){' — live' if live else ''}")
    return True


def fetch_and_store(deployments: list[str] | None = None, force: bool = False) -> list[str]:
    """Store every changed deployment (or only `deployments`); returns the
    errors, so a scheduled run can fail on them."""
    ch_client = get_ch_client()
    entries = pick_variants(list_datasets())
    if deployments:
        wanted = set(deployments)
        entries = [e for e in entries if e["deployment_id"] in wanted]
        missing = wanted - {e["deployment_id"] for e in entries}
        if missing:
            print(f"Not on the Glider DAC in our region: {', '.join(sorted(missing))}")

    errors = []
    for entry in entries:
        try:
            store_deployment(ch_client, entry, force=force)
        except FetchError as e:
            print(f"  ERROR: {e}")
            errors.append(str(e))
    print("\nDone.")
    return errors


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Fetch IOOS Glider DAC deployments → ClickHouse.")
    which = parser.add_mutually_exclusive_group(required=True)
    which.add_argument("--deployment", action="append", metavar="ID",
                       help="Deployment id (the dataset id without -delayed), repeatable.")
    which.add_argument("--all", action="store_true", help="Every deployment in the region.")
    parser.add_argument("--force", action="store_true", help="Re-fetch even if unchanged.")
    args = parser.parse_args()
    fetch_and_store(deployments=None if args.all else args.deployment, force=args.force)
