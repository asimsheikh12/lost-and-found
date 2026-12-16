"""Background jobs. Run with: uv run arq worker.main.WorkerSettings"""

import logging

from arq.connections import RedisSettings

from core.config import get_settings
from core.db import dispose_engine

log = logging.getLogger("worker")


async def ping(ctx: dict) -> str:
    """Placeholder job: arq refuses to start with no functions. The lost and found jobs
    (CAPSTONE_ARCHITECTURE.md section 23) replace it."""
    return "pong"


async def shutdown(ctx: dict) -> None:
    await dispose_engine()


class WorkerSettings:
    functions = [ping]
    on_shutdown = shutdown
    redis_settings = RedisSettings.from_dsn(get_settings().redis_url)
    max_tries = 3
    job_timeout = 600
