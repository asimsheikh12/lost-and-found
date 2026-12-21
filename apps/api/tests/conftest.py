import asyncio
import os
from contextlib import asynccontextmanager

from cryptography.fernet import Fernet
from langchain_core.embeddings import DeterministicFakeEmbedding
from langgraph.checkpoint.memory import InMemorySaver

# Settings require an encryption key. Tests get a throwaway one unless the shell set it.
os.environ.setdefault("RECOVERY_ENCRYPTION_KEYS", Fernet.generate_key().decode())
# Tests never send traces, even when .env has real Langfuse keys.
os.environ["LANGFUSE_PUBLIC_KEY"] = os.environ["LANGFUSE_SECRET_KEY"] = ""

from datetime import timedelta

import psycopg
import pytest
from asgi_lifespan import LifespanManager
from httpx import ASGITransport, AsyncClient
from psycopg import sql
from redis.asyncio import Redis
from sqlalchemy import make_url
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

from app import main
from app import migrate as migrate_module
from app.auth import start_session
from app.deps import get_session, get_sessions
from core.config import get_settings
from core.db.models import EMBEDDING_DIM
from core.lostfound import search
from core.lostfound.assistant import build_assistant

ONE_TEST_RUN_AT_A_TIME = 7_420_001  # any number no other code locks on


@pytest.fixture(scope="session")
def database_url():
    """A throwaway `<name>_test` database, recreated and migrated once per test run.

    Sync on purpose: Alembic's env.py starts its own event loop (see app/migrate.py).
    """
    url = make_url(get_settings().database_url)
    test_db = f"{url.database}_test"  # always a new name, never the configured database
    test_url = url.set(database=test_db).render_as_string(hide_password=False)

    server = url.set(drivername="postgresql", database="postgres")
    with psycopg.connect(server.render_as_string(hide_password=False), autocommit=True) as conn:
        # One run at a time: runs share this database and Redis database 15, and a second run would
        # drop the database under the first. Postgres frees the lock when this connection closes,
        # even if the run is killed.
        conn.execute("SELECT pg_advisory_lock(%s)", (ONE_TEST_RUN_AT_A_TIME,))
        name = sql.Identifier(test_db)
        conn.execute(sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(name))
        conn.execute(sql.SQL("CREATE DATABASE {}").format(name))

        with pytest.MonkeyPatch.context() as mp:
            mp.setenv("DATABASE_URL", test_url)
            get_settings.cache_clear()
            migrate_module.main()
            yield test_url
        get_settings.cache_clear()


@pytest.fixture(scope="session")
def db_engine(database_url):
    # NullPool: each test has its own event loop, and a pooled connection can't cross loops.
    return create_async_engine(database_url, poolclass=NullPool)


@pytest.fixture
async def db_session(db_engine):
    """A session whose commits only release a savepoint; everything rolls back after the test."""
    async with db_engine.connect() as conn:
        outer = await conn.begin()
        session = AsyncSession(
            bind=conn, join_transaction_mode="create_savepoint", expire_on_commit=False
        )
        try:
            yield session
        finally:
            await session.close()
            await outer.rollback()


# Same text, same vector, with no model download. Tests that need a vector for a query use it.
FAKE_EMBEDDINGS = DeterministicFakeEmbedding(size=EMBEDDING_DIM)


class FakeQueue:
    """Stands in for arq's pool and records every job, so tests can assert on what was queued."""

    def __init__(self) -> None:
        self.jobs: list[tuple[str, tuple, dict]] = []

    async def enqueue_job(self, function: str, *args, **kwargs) -> None:
        self.jobs.append((function, args, kwargs))


@pytest.fixture
def queue():
    return FakeQueue()


@pytest.fixture
async def redis():
    """Redis database 15, emptied for each test, so tests never touch development sessions."""
    client = Redis.from_url(get_settings().redis_url, db=15)
    await client.flushdb()
    yield client
    await client.aclose()


@pytest.fixture
async def client(monkeypatch, db_session, queue, redis):
    """The app on the test's event loop, with the test's DB session, the fake queue and test Redis.

    Uses a fake model, so tests need no API keys.
    """

    @asynccontextmanager
    async def fake_resources(app):
        app.state.queue = queue
        app.state.redis = redis
        app.state.assistant = build_assistant(InMemorySaver())
        yield

    one_at_a_time = asyncio.Lock()  # a streamed reply starts while its request is still closing

    async def test_session():
        # Same commit/rollback contract as core.db.session_scope, on the test's session.
        async with one_at_a_time:
            try:
                yield db_session
                await db_session.commit()
            except Exception:
                await db_session.rollback()
                raise

    monkeypatch.setattr(main, "lifespan_resources", fake_resources)
    monkeypatch.setattr(search, "get_embeddings", lambda: FAKE_EMBEDDINGS)
    app = main.create_app()
    app.dependency_overrides[get_session] = test_session
    app.dependency_overrides[get_sessions] = lambda: asynccontextmanager(test_session)
    async with (
        LifespanManager(app),
        AsyncClient(transport=ASGITransport(app=app), base_url="https://test") as c,
    ):
        yield c


@pytest.fixture
def photo_store(monkeypatch, tmp_path):
    """Photos go to a temporary folder for the test."""
    monkeypatch.setenv("RECOVERY_PHOTO_STORE", f"file:{tmp_path}")
    get_settings.cache_clear()
    yield tmp_path
    get_settings.cache_clear()


@pytest.fixture
async def counter_staff(client, db_session, redis):
    """A counter staff member at RCK-1, already signed in on `client`."""
    from tests import factories

    op = await factories.add(db_session, factories.operator())
    counter = await factories.add(db_session, factories.counter(op, "RCK-1"))
    staff = await factories.add(db_session, factories.staff(op, "counter_staff", counter.id))
    await db_session.commit()  # so a request that fails and rolls back keeps these rows
    client.cookies["session"] = await start_session(redis, staff, timedelta(hours=1))
    return staff
