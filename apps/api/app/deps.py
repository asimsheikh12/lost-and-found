"""App-lifetime resources (job queue, DB, tracing) and their FastAPI dependencies."""

import asyncio
from collections.abc import AsyncIterator
from contextlib import AsyncExitStack, asynccontextmanager
from typing import Annotated

from arq import create_pool
from arq.connections import ArqRedis, RedisSettings
from fastapi import Depends, FastAPI, Request
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from core.config import get_settings
from core.db import dispose_engine, session_scope
from core.llm import get_embeddings
from core.tracing import shutdown_tracing


@asynccontextmanager
async def lifespan_resources(app: FastAPI):
    settings = get_settings()
    async with AsyncExitStack() as stack:
        stack.push_async_callback(dispose_engine)
        stack.callback(shutdown_tracing)
        app.state.queue = await create_pool(RedisSettings.from_dsn(settings.redis_url))
        stack.push_async_callback(app.state.queue.aclose)
        app.state.redis = Redis.from_url(settings.redis_url)  # sessions
        stack.push_async_callback(app.state.redis.aclose)
        # Load the search model now, not inside the first passenger's request (it can download).
        await asyncio.to_thread(get_embeddings)
        yield


def get_queue(request: Request) -> ArqRedis:
    return request.app.state.queue


def get_redis(request: Request) -> Redis:
    return request.app.state.redis


async def get_session() -> AsyncIterator[AsyncSession]:
    """A DB session per request: commits if the handler succeeds, rolls back if it raises."""
    async for session in session_scope():
        yield session


# scope="function": commit before the response goes out. With FastAPI's default the commit runs
# after the response, so a browser's next request could miss what this one just wrote.
Session = Annotated[AsyncSession, Depends(get_session, scope="function")]
