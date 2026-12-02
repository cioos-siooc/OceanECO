"""The LiveOcean `run` command, as a Prefect flow on a schedule.

    python -m LO.flows        # serve: register the deployment, poll for runs

Same shape and choices as SSC/flows.py (read its docstring): steps come from
`cli.pipeline_steps()`, one task run per step, run sequentially; one run at a
time with overlaps cancelled; no task retries (failed_* rows are retried by
the next run, up to LO_MAX_RETRY_ATTEMPTS). Served by the `lo-scheduler`
compose service. Each run ends with an `oceaneco-lo-status` artifact and is
marked Failed when any run row entered a failed_* state during it.

A backfill runs from the UI's "Run -> custom" with `backfill` (and `start`).
"""

# No `from __future__ import annotations`: see SSC/flows.py.
import datetime as dt
import logging
import os

from prefect import flow
from prefect.artifacts import create_markdown_artifact
from prefect.states import Completed, Failed, State

from LO import cli
from LO.config import STATUS_TABLE
from SSC.flows import _bool_env, run_step

# LiveOcean publishes one run a day; checking every 3 hours picks it up the
# same morning. Offset from SSC's `0 */3` so the two don't start together.
DEFAULT_CRON = '30 */3 * * *'

SUMMARY_DAYS = 7

LOGGERS = ('LiveOcean', 'nc2tile')


def _status_summary(client, since: dt.datetime) -> tuple[str, int]:
    """Markdown for the end-of-run artifact, and how many runs entered a
    failed_* state at or after `since`."""
    cutoff = (dt.datetime.utcnow().date() - dt.timedelta(days=SUMMARY_DAYS)).isoformat()
    rows = client.query(
        f"""
        SELECT run_date, status, attempts, error_message, updated_at
        FROM {STATUS_TABLE} FINAL
        WHERE run_date >= toDate('{cutoff}')
        ORDER BY run_date DESC
        """
    ).result_rows
    failed = [r for r in rows if r[1].startswith('failed_') and r[4] >= since]

    lines = [f'### LiveOcean runs, last {SUMMARY_DAYS} days', '',
             '| run | status | attempts | error |', '|---|---|---:|---|']
    lines += [f'| {d} | {status} | {attempts} | {err.replace("|", "/")[:200]} |'
              for d, status, attempts, err, _ in rows] or ['| — | — | 0 | |']
    return '\n'.join(lines), len(failed)


@flow(name='oceaneco-lo-pipeline', log_prints=True)
def lo_pipeline(
    date: dt.date | None = None,
    limit: int = 10,
    workers: int = 4,
    force: bool = False,
    init_days: int = 3,
    backfill: bool = False,
    start: dt.date | None = None,
) -> State:
    """check -> download -> compute -> image -> ingest -> sync. Without
    `date`, sweeps pending runs (up to `limit` per step); with `date`, scopes
    the pipeline to that run. `backfill` makes check seed every run since
    `start` (default: the archive start)."""
    # See SSC/flows.py: the extra loggers need an explicit level.
    for name in LOGGERS:
        logging.getLogger(name).setLevel(logging.INFO)
    logging.getLogger('httpx').setLevel(logging.WARNING)

    started = dt.datetime.now(dt.timezone.utc).replace(tzinfo=None, microsecond=0)
    client = cli._get_client()
    try:
        for name, step in cli.pipeline_steps(client, date_val=date, limit=limit, workers=workers,
                                             force=force, init_days=init_days,
                                             backfill=backfill, start=start):
            run_step(name, step)

        summary, n_failed = _status_summary(client, started)
    finally:
        client.close()

    create_markdown_artifact(key='oceaneco-lo-status', markdown=summary,
                             description='LiveOcean_status after this run')
    if n_failed:
        return Failed(message=f'{n_failed} run(s) entered failed_* during this run')
    return Completed(message='All steps completed; no runs failed')


if __name__ == '__main__':
    # Serve the package's flow, not __main__'s: see SSC/flows.py.
    from prefect import serve
    from prefect.client.schemas.objects import ConcurrencyLimitConfig, ConcurrencyLimitStrategy
    from prefect.deployments.runner import EntrypointType

    from LO.flows import lo_pipeline as served

    deployment = served.to_deployment(
        name='OceanECO-LO',
        tags=['oceaneco'],
        description='LiveOcean pipeline (ocean-acidification-dashboard): '
                    'check -> download -> compute -> image -> ingest -> sync',
        cron=os.environ.get('RUN_CRON', DEFAULT_CRON),
        paused=_bool_env('RUN_SCHEDULE_PAUSED'),
        parameters={
            'limit': int(os.environ.get('RUN_LIMIT', '10')),
            'workers': int(os.environ.get('RUN_WORKERS', '4')),
        },
        concurrency_limit=ConcurrencyLimitConfig(
            limit=1, collision_strategy=ConcurrencyLimitStrategy.CANCEL_NEW,
        ),
        entrypoint_type=EntrypointType.MODULE_PATH,
    )
    serve(deployment, limit=1)
