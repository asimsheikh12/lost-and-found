"""Background jobs. Run with: uv run arq worker.main.WorkerSettings

Job logic lives in core, so the API's tests can call it directly. These wrappers only open a
database session and turn core's "try again later" into arq's Retry.
"""

import logging
import uuid

from arq import Retry
from arq.connections import RedisSettings

from core.config import get_settings
from core.db import dispose_engine, session_scope
from core.lostfound import intake

log = logging.getLogger("worker")


async def describe_found_item(ctx: dict, item_id: str) -> None:
    try:
        async for session in session_scope():
            await intake.describe_found_item(session, uuid.UUID(item_id))
    except intake.TryAgainLater as e:
        raise Retry(defer=e.seconds) from e


async def shutdown(ctx: dict) -> None:
    await dispose_engine()


class WorkerSettings:
    functions = [describe_found_item]
    on_shutdown = shutdown
    redis_settings = RedisSettings.from_dsn(get_settings().redis_url)
    max_tries = intake.MAX_ATTEMPTS + 1  # Retry counts as a try; core gives up after 3 failures
    job_timeout = 600
