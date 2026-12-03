"""Database-backed helpers for the `/variables` API endpoint.

Returns one entry per (source, variable): metadata from
shared/variable_config.yml plus the instants this server's own ClickHouse
holds for that source. A source with nothing synced is left out.
"""
from __future__ import annotations

import datetime
from typing import Dict, List, Optional

from shared.variable_config import get_source, load_variable_config

from modules.clickhouse_helpers import get_ch_client
from modules.sync_hourly import HOURLY_RETENTION_DAYS
from modules.sync_hourly import ensure_schema as _ensure_sync_schema


def _get_ssc_variables() -> List[Dict]:
    """SalishSeaCast variable metadata + available datetimes.

    Metadata (unit/colormap/bounds/depths/precision) comes from
    shared/variable_config.yml — see that file for why it's safe to hardcode.

    Available datetimes come from this server's own SalishSeaCast_sync_log,
    not from PROCESS's SalishSeaCast_status: status='success' here means
    this server has independently verified (by row count, see
    modules/sync_hourly.py) that the date's WebP tiles and ClickHouse rows
    have actually landed *here* — which is what the frontend needs, and is a
    stronger signal than PROCESS's own pipeline-progress bookkeeping on a
    different machine.

    Limited to the hourly retention window (HOURLY_RETENTION_DAYS back from
    the newest synced date), the hours prune_hourly keeps; older dates are
    served as daily/monthly means.

    All SalishSeaCast variables move through the pipeline as a bundle (see
    process/SSC/cli.py's check_image/promote semantics), so they all share
    the exact same available-datetimes list — computed once here, not per
    variable.
    """
    client = get_ch_client()
    try:
        _ensure_sync_schema(client)
        result = client.query(
            "SELECT date FROM SalishSeaCast_sync_log FINAL WHERE status = 'success' ORDER BY date"
        )
        success_dates = [row[0] for row in result.result_rows]
    finally:
        client.close()
    if success_dates and HOURLY_RETENTION_DAYS > 0:
        first_kept = success_dates[-1] - datetime.timedelta(days=HOURLY_RETENTION_DAYS - 1)
        success_dates = [d for d in success_dates if d >= first_kept]

    dts = sorted(
        datetime.datetime.combine(d, datetime.time(0, 30)) + datetime.timedelta(hours=h)
        for d in success_dates
        for h in range(24)
    )

    return _entries('SalishSeaCast', dts)


def _get_lo_variables() -> List[Dict]:
    """LiveOcean entries, or none until a day has synced. Instants come from
    LiveOcean_days (one row per valid day, written by the sync import): each
    day's `steps` 4-hourly outputs from 00Z, so the newest run's 3-day
    forecast ends on its last day's 00Z."""
    step = datetime.timedelta(hours=get_source('LiveOcean')['step_hours'])
    client = get_ch_client()
    try:
        if not int(client.command("EXISTS TABLE LiveOcean_days")):
            return []
        days = client.query(
            "SELECT day, argMax(steps, run_date), max(run_date) FROM LiveOcean_days GROUP BY day ORDER BY day"
        ).result_rows
    finally:
        client.close()
    if not days:
        return []
    dts = [datetime.datetime.combine(d, datetime.time()) + i * step for d, steps, _ in days for i in range(steps)]
    return _entries('LiveOcean', dts, run_date=max(r for _, _, r in days).isoformat())


def _entries(source: str, dts: list, run_date: Optional[str] = None) -> List[Dict]:
    """One `/variables` entry per variable of `source`. Each carries its
    source's metadata too, so the frontend can read it off any entry."""
    registry = load_variable_config()['variables']
    src = get_source(source)
    return [
        {
            "var": var,
            "name": meta.get('name', var),
            "short": meta.get('short', meta.get('name', var)),
            "dts": dts,
            "colormapMin": meta['colormapMin'],
            "colormapMax": meta['colormapMax'],
            "depths": src['depths'],
            "precision": meta['precision'],
            "colormap": meta['colormap'],
            "bounds": src['bounds'],
            "source": source,
            "sourceLabel": src.get('label', source),
            "stepHours": src['step_hours'],
            "forecast": bool(src.get('forecast')),
            # Newest run behind the instants; null for a hindcast.
            "runDate": run_date,
            "capabilities": src.get('capabilities', {}),
            "unit": meta['unit'],
            "alt_units": meta.get('alt_units', []),
        }
        for var in src['variables']
        for meta in [registry[var]]
    ]


def get_variables() -> List[Dict]:
    return _get_ssc_variables() + _get_lo_variables()
