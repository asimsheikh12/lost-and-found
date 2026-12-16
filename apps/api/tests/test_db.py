from pathlib import Path

from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import text

from app.migrate import ALEMBIC_INI
from core.db import Base


async def test_test_database_is_migrated_to_head(db_session):
    head = ScriptDirectory.from_config(Config(str(ALEMBIC_INI))).get_current_head()
    assert await db_session.scalar(text("SELECT version_num FROM alembic_version")) == head
    assert await db_session.scalar(text("SELECT to_regclass('checkpoints')")) is not None


async def test_commits_and_rollbacks_stay_inside_the_test(db_session, db_engine):
    await db_session.execute(text("CREATE TABLE probe (x int)"))
    await db_session.commit()
    await db_session.execute(text("INSERT INTO probe VALUES (1)"))
    await db_session.rollback()  # like a route that fails after an earlier commit

    # The rollback undid only the insert; the committed table is still there for this test.
    assert await db_session.scalar(text("SELECT count(*) FROM probe")) == 0
    async with db_engine.connect() as other:
        assert await other.scalar(text("SELECT to_regclass('probe')")) is None


async def test_models_match_the_migrations(db_session):
    """Fails when a model changes without a migration (`pnpm db:revision "..."`)."""

    def ours(obj, name, type_, reflected, compare_to) -> bool:
        # LangGraph's checkpoint tables aren't ours, as in migrations/env.py.
        return not (type_ == "table" and reflected and name not in Base.metadata.tables)

    def diff(sync_conn):
        context = MigrationContext.configure(
            sync_conn, opts={"include_object": ours, "compare_type": True}
        )
        return compare_metadata(context, Base.metadata)

    connection = await db_session.connection()
    assert await connection.run_sync(diff) == []


def test_routes_commit_before_they_answer():
    """Routes take `Session` from app.deps, whose scope="function" commits before the response.
    A plain Depends(get_session) commits after it, so the browser's next request could miss the
    write (a new account's first claim failed with 401 this way)."""
    app_dir = Path(__file__).parent.parent / "app"
    plain = [p.name for p in app_dir.rglob("*.py") if "Depends(get_session)" in p.read_text()]
    assert plain == []
