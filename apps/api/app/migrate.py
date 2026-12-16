"""Bring the database schema up to date: `python -m app.migrate`.

Runs the Alembic migrations, then creates LangGraph's checkpointer tables. Those can't be a
migration: LangGraph's setup uses CREATE INDEX CONCURRENTLY, which can't run inside a
transaction, and it tracks its own schema versions (CAPSTONE_ARCHITECTURE.md section 5.8).
"""

import asyncio
from pathlib import Path

from alembic import command
from alembic.config import Config
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver

from core.config import get_settings

ALEMBIC_INI = Path(__file__).resolve().parent.parent / "alembic.ini"


async def _setup_checkpointer() -> None:
    async with AsyncPostgresSaver.from_conn_string(get_settings().psycopg_url) as saver:
        await saver.setup()


def main() -> None:
    # Not async: migrations/env.py starts its own event loop with asyncio.run().
    command.upgrade(Config(str(ALEMBIC_INI)), "head")
    asyncio.run(_setup_checkpointer())


if __name__ == "__main__":
    main()
