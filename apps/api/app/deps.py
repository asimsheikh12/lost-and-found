"""App-lifetime resources (job queue, DB, tracing) and their FastAPI dependencies."""

from collections.abc import AsyncIterator
from contextlib import AsyncExitStack, asynccontextmanager

from arq import create_pool
from arq.connections import ArqRedis, RedisSettings
from fastapi import FastAPI, Request
from sqlalchemy.ext.asyncio import AsyncSession

from core.config import get_settings
from core.db import dispose_engine, session_scope
from core.tracing import shutdown_tracing


@asynccontextmanager
async def lifespan_resources(app: FastAPI):
    settings = get_settings()
    async with AsyncExitStack() as stack:
        stack.push_async_callback(dispose_engine)
        stack.callback(shutdown_tracing)
        app.state.queue = await create_pool(RedisSettings.from_dsn(settings.redis_url))
        stack.push_async_callback(app.state.queue.aclose)
        yield


def get_queue(request: Request) -> ArqRedis:
    return request.app.state.queue


async def get_session() -> AsyncIterator[AsyncSession]:
    """A DB session per request: commits if the handler succeeds, rolls back if it raises."""
    async for session in session_scope():
        yield session
