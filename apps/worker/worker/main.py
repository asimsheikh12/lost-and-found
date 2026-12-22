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
from core.lostfound import (
    custody,
    expiry,
    indexing,
    intake,
    judging,
    matching,
    purge,
    questions,
    reports,
)
from core.lostfound.hours import IST
from core.notify import alerts
from core.tracing import shutdown_tracing

log = logging.getLogger("worker")


async def describe_found_item(ctx: dict, item_id: str) -> None:
    try:
        async with session_scope() as session:
            await intake.describe_found_item(session, uuid.UUID(item_id))
    except intake.TryAgainLater as e:
        raise Retry(defer=e.seconds) from e


async def index_and_match_found_item(ctx: dict, item_id: str) -> None:
    # Two transactions: the vector is committed first, so a report that opens meanwhile finds it.
    try:
        async with session_scope() as session:
            indexed = await indexing.index_found_item(session, uuid.UUID(item_id))
        if indexed:
            async with session_scope() as session:
                await matching.match_found_item(session, uuid.UUID(item_id))
    except intake.TryAgainLater as e:
        raise Retry(defer=e.seconds) from e


async def index_and_match_lost_report(ctx: dict, report_id: str) -> None:
    try:
        async with session_scope() as session:
            items = await indexing.index_lost_report(session, uuid.UUID(report_id))
        for item_id in items:
            await ctx["redis"].enqueue_job("index_and_match_found_item", str(item_id))
        async with session_scope() as session:
            await matching.match_lost_report(session, uuid.UUID(report_id))
    except intake.TryAgainLater as e:
        raise Retry(defer=e.seconds) from e


async def prepare_verification_questions(ctx: dict, item_id: str, version: int) -> None:
    async with session_scope() as session:
        await questions.prepare_verification_questions(session, uuid.UUID(item_id), version)


async def judge_claim_answers(ctx: dict, claim_id: str) -> None:
    try:
        async with session_scope() as session:
            await judging.judge_claim_answers(session, uuid.UUID(claim_id))
    except intake.TryAgainLater as e:
        raise Retry(defer=e.seconds) from e


async def extract_lost_report(ctx: dict, report_id: str) -> None:
    try:
        async with session_scope() as session:
            await reports.extract_lost_report(session, uuid.UUID(report_id))
    except intake.TryAgainLater as e:
        raise Retry(defer=e.seconds) from e
    await ctx["redis"].enqueue_job("index_and_match_lost_report", report_id)


async def sweep(ctx: dict) -> None:
    """Re-queues work that waited too long. Reads in one transaction, queues after it ends."""
    async with session_scope() as session:
        jobs = await indexing.stale_jobs(session, datetime.now(UTC))
    for name, args in jobs:
        await ctx["redis"].enqueue_job(name, *args)
    if jobs:
        log.info("sweeper re-queued %d jobs", len(jobs))


async def send_due_emails(ctx: dict) -> None:
    async with session_scope() as session:
        await alerts.send_due_emails(session)


async def expire_claims(ctx: dict) -> None:
    async with session_scope() as session:
        closed = await expiry.expire_claims(session)
        await expiry.remind_claimants(session)
    log.info("closed %d claims past their deadline", closed)


async def expire_lost_reports(ctx: dict) -> None:
    async with session_scope() as session:
        closed = await reports.expire_lost_reports(session)
    log.info("closed %d lost reports past their date", closed)


async def mark_unclaimed_items(ctx: dict) -> None:
    async with session_scope() as session:
        marked = await custody.mark_unclaimed_items(session)
    log.info("marked %d items unclaimed", marked)


async def purge_expired_personal_data(ctx: dict) -> None:
    async with session_scope() as session:
        counts = await purge.purge_expired_personal_data(session)
    log.info("deleted expired personal data: %s", counts)


async def shutdown(ctx: dict) -> None:
    shutdown_tracing()
    await dispose_engine()


class WorkerSettings:
    functions = [
        describe_found_item,
        index_and_match_found_item,
        prepare_verification_questions,
        judge_claim_answers,
        extract_lost_report,
        index_and_match_lost_report,
    ]
    # run_at_startup also indexes seeded items the first time the worker starts
    cron_jobs = [
        cron(sweep, minute=set(range(0, 60, 5)), run_at_startup=True),
        cron(send_due_emails),  # every minute
        # Daily, when counters are closed, and at startup in case the worker was off at 3 am.
        cron(expire_claims, hour=3, minute=0, run_at_startup=True),
        cron(expire_lost_reports, hour=3, minute=10, run_at_startup=True),
        cron(mark_unclaimed_items, hour=3, minute=20, run_at_startup=True),
        cron(purge_expired_personal_data, hour=3, minute=30, run_at_startup=True),
    ]
    timezone = IST  # cron hours are Indian time
    on_shutdown = shutdown
    redis_settings = RedisSettings.from_dsn(get_settings().redis_url)
    max_tries = intake.MAX_ATTEMPTS + 1  # Retry counts as a try; core gives up after 3 failures
    job_timeout = 600
