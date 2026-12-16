from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import text

from app.migrate import ALEMBIC_INI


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
