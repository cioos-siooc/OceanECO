"""SalishSeaCast model tables: the one copy of their DDL, used by process/
(ingest writes them) and api/ (sync imports into them).

Each variable is stored as `{var}_q` Nullable(Int32) = round(value / precision),
precision from variable_config.yml, and decoded by ALIAS columns, so readers
keep using the old names: `{var}` in the hourly table, `{var}_mean` in the
daily one (mean only; there are no min/max columns). SELECT * skips ALIAS
columns, so an export carries only the `_q` columns.

The hourly table has no TTL: dropping old months is a separate, explicit step.
"""
from __future__ import annotations

from shared.variable_config import load_variable_config

HOURLY_TABLE = 'SalishSeaCast_hourly'
DAILY_TABLE = 'SalishSeaCast_daily'

# Column order of both tables.
SSC_VARIABLES: list[str] = [
    'temperature', 'salinity', 'total_alkalinity', 'dissolved_oxygen', 'dissolved_inorganic_carbon',
    'ph_total', 'omega_arag', 'omega_cal',
    'nitrate', 'diatoms', 'flagellates',
]


def precision(var: str) -> float:
    meta = load_variable_config()['variables'].get(var)
    if not meta or 'precision' not in meta:
        raise KeyError(f'{var} has no precision in shared/variable_config.yml')
    return float(meta['precision'])


def _q_cols() -> str:
    return ',\n  '.join(f'{v}_q Nullable(Int32) CODEC(T64, ZSTD(6))' for v in SSC_VARIABLES)


def _alias_cols(suffix: str) -> str:
    return ',\n  '.join(f'{v}{suffix} Nullable(Float32) ALIAS toFloat32({v}_q * {precision(v)!r})'
                        for v in SSC_VARIABLES)


def hourly_sql(table: str = HOURLY_TABLE) -> str:
    return f"""CREATE TABLE IF NOT EXISTS {table} (
  time DateTime CODEC(DoubleDelta, ZSTD(4)),
  depth Float32 CODEC(Gorilla(4), ZSTD(4)),
  gridX UInt16 CODEC(DoubleDelta, ZSTD(4)),
  gridY UInt16 CODEC(DoubleDelta, ZSTD(4)),
  {_q_cols()},
  {_alias_cols('')}
) ENGINE = MergeTree
PARTITION BY toYYYYMM(time)
ORDER BY (gridX, gridY, depth, time)"""


def daily_sql(table: str = DAILY_TABLE) -> str:
    return f"""CREATE TABLE IF NOT EXISTS {table} (
  time Date,
  depth Float32,
  gridX UInt16,
  gridY UInt16,
  {_q_cols()},
  {_alias_cols('_mean')}
) ENGINE = MergeTree
PARTITION BY toYear(time)
ORDER BY (gridX, gridY, time, depth)"""


# The bottom layer: per cell and time step, each variable's deepest non-NULL
# value (argMax skips NULLs), stored as depth -1 rows like LiveOcean's.
BOTTOM_DEPTH = -1.0


def write_bottom_rows(client, table: str, where: str) -> None:
    """Replace the -1 rows of `table`'s rows matching `where` (a SQL filter on
    time) with ones derived from that range's level rows."""
    if client.query(f'SELECT count() FROM {table} WHERE depth = {BOTTOM_DEPTH} AND ({where})').result_rows[0][0]:
        client.command(f'DELETE FROM {table} WHERE depth = {BOTTOM_DEPTH} AND ({where})')
    q_cols = [f'{v}_q' for v in SSC_VARIABLES]
    # No `AS depth` alias on the constant: ClickHouse aliases are query-wide, so
    # argMax(…, depth) would see it. INSERT maps the SELECT by position.
    client.command(
        f'INSERT INTO {table} (time, depth, gridX, gridY, {", ".join(q_cols)}) '
        f'SELECT time, {BOTTOM_DEPTH}, gridX, gridY, {", ".join(f"argMax({c}, depth)" for c in q_cols)} '
        f'FROM {table} WHERE depth != {BOTTOM_DEPTH} AND ({where}) GROUP BY time, gridX, gridY')


def backfill_bottom(client, table: str, start, end) -> None:
    """write_bottom_rows over [start, end] (dates), a day at a time for the
    hourly table and a month at a time for the daily one (bounds memory)."""
    import logging
    from datetime import timedelta
    log = logging.getLogger('ssc_bottom_backfill')
    d = start
    while d <= end:
        nxt = d + timedelta(days=1) if table == HOURLY_TABLE else (d.replace(day=28) + timedelta(days=4)).replace(day=1)
        upto = min(nxt, end + timedelta(days=1))
        where = f"time >= '{d}' AND time < '{upto}'"
        if client.query(f'SELECT count() FROM {table} WHERE {where} LIMIT 1').result_rows[0][0]:
            write_bottom_rows(client, table, where)
            log.info('%s: bottom rows written for %s .. %s', table, d, upto - timedelta(days=1))
        d = upto


if __name__ == '__main__':
    # One-off backfill of the -1 bottom rows over rows already in a table:
    #   python -m shared.ssc_schema [--table hourly|daily|both] [--start D] [--end D]
    # Rerunnable: each day/month's -1 rows are replaced, so --start resumes.
    import argparse
    import logging
    from datetime import date

    from shared.nc2tile import _get_ch_client

    logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(message)s')
    p = argparse.ArgumentParser(prog='python -m shared.ssc_schema',
                                description='Backfill SalishSeaCast bottom-layer (depth -1) rows')
    p.add_argument('--table', choices=('hourly', 'daily', 'both'), default='both')
    p.add_argument('--start', type=date.fromisoformat, help='default: the table\'s first date')
    p.add_argument('--end', type=date.fromisoformat, help='default: the table\'s last date')
    a = p.parse_args()
    ch = _get_ch_client()
    for t in ([HOURLY_TABLE, DAILY_TABLE] if a.table == 'both' else
              [HOURLY_TABLE if a.table == 'hourly' else DAILY_TABLE]):
        lo, hi = ch.query(f'SELECT toDate(min(time)), toDate(max(time)) FROM {t}').result_rows[0]
        if not ch.query(f'SELECT count() FROM {t}').result_rows[0][0]:
            continue
        backfill_bottom(ch, t, a.start or lo, a.end or hi)
