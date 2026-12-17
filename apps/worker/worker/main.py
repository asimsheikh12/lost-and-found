"""Background jobs. Run with: uv run arq worker.main.WorkerSettings

Job logic lives in core, so the API's tests can call it directly. These wrappers only open a
database session and turn core's "try again later" into arq's Retry.
"""

import logging
import uuid
from datetime import UTC, datetime

from arq import Retry, cron
from arq.connections import RedisSettings

from core.config import get_settings
from core.db import dispose_engine, session_scope
from core.lostfound import expiry, indexing, intake, judging, questions, reports
from core.lostfound.hours import IST

log = logging.getLogger("worker")


async def describe_found_item(ctx: dict, item_id: str) -> None:
    try:
        async for session in session_scope():
            await intake.describe_found_item(session, uuid.UUID(item_id))
    except intake.TryAgainLater as e:
        raise Retry(defer=e.seconds) from e


async def index_found_item(ctx: dict, item_id: str) -> None:
    async for session in session_scope():
        await indexing.index_found_item(session, uuid.UUID(item_id))


async def prepare_verification_questions(ctx: dict, item_id: str, version: int) -> None:
    async for session in session_scope():
        await questions.prepare_verification_questions(session, uuid.UUID(item_id), version)


async def judge_claim_answers(ctx: dict, claim_id: str) -> None:
    try:
        async for session in session_scope():
            await judging.judge_claim_answers(session, uuid.UUID(claim_id))
    except intake.TryAgainLater as e:
        raise Retry(defer=e.seconds) from e


async def extract_lost_report(ctx: dict, report_id: str) -> None:
    try:
        async for session in session_scope():
            await reports.extract_lost_report(session, uuid.UUID(report_id))
    except intake.TryAgainLater as e:
        raise Retry(defer=e.seconds) from e


async def sweep(ctx: dict) -> None:
    """Re-queues work that waited too long. Reads in one transaction, queues after it ends."""
    async for session in session_scope():
        jobs = await indexing.stale_jobs(session, datetime.now(UTC))
    for name, args in jobs:
        await ctx["redis"].enqueue_job(name, *args)
    if jobs:
        log.info("sweeper re-queued %d jobs", len(jobs))


async def expire_claims(ctx: dict) -> None:
    async for session in session_scope():
        closed = await expiry.expire_claims(session)
    log.info("closed %d claims past their deadline", closed)


async def shutdown(ctx: dict) -> None:
    await dispose_engine()


class WorkerSettings:
    functions = [
        describe_found_item,
        index_found_item,
        prepare_verification_questions,
        judge_claim_answers,
        extract_lost_report,
    ]
    # run_at_startup also indexes seeded items the first time the worker starts
    cron_jobs = [
        cron(sweep, minute=set(range(0, 60, 5)), run_at_startup=True),
        # Daily, when counters are closed. A missed run catches up the next night.
        cron(expire_claims, hour=3, minute=0),
    ]
    timezone = IST  # cron hours are Indian time
    on_shutdown = shutdown
    redis_settings = RedisSettings.from_dsn(get_settings().redis_url)
    max_tries = intake.MAX_ATTEMPTS + 1  # Retry counts as a try; core gives up after 3 failures
    job_timeout = 600
