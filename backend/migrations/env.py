"""Alembic environment (async).

The URL comes from the app settings (same .env as the app) — or from `config.attributes["db_url"]` when a
test runs migrations against `daleel_test`. Importing `daleel.db.models` registers all 33 tables.
"""
from __future__ import annotations

import asyncio
from logging.config import fileConfig

from alembic import context
from alembic.operations import ops
from sqlalchemy import pool
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import create_async_engine

import daleel.db.models  # noqa: F401  (registers every table on Base.metadata)
from daleel.core.config import get_settings
from daleel.db.base import Base

config = context.config
if config.config_file_name is not None and config.attributes.get("configure_logger", True):
    fileConfig(config.config_file_name)

target_metadata = Base.metadata


def _url() -> str:
    return str(config.attributes.get("db_url") or get_settings().db.url)


def _drop_redundant_index_drops(context_: object, revision: object, directives: list[ops.MigrationScript]) -> None:
    """Autogenerate writes `drop_index` before `drop_table` in downgrade(). MySQL refuses to drop an index a
    foreign key still uses, and dropping the table removes its indexes anyway → remove those drop_index ops."""
    for script in directives:
        for container in script.downgrade_ops_list:
            dropped = {op.table_name for op in container.ops if isinstance(op, ops.DropTableOp)}
            kept: list[ops.MigrateOperation] = []
            for op in container.ops:
                if isinstance(op, ops.ModifyTableOps) and op.table_name in dropped:
                    op.ops = [o for o in op.ops if not isinstance(o, ops.DropIndexOp)]
                    if not op.ops:
                        continue
                kept.append(op)
            container.ops = kept


def _configure(connection: Connection | None = None, url: str | None = None) -> None:
    context.configure(
        connection=connection,
        url=url,
        target_metadata=target_metadata,
        compare_type=True,                 # detect column type changes, not just new columns
        compare_server_default=True,
        render_as_batch=False,
        literal_binds=url is not None,
        process_revision_directives=_drop_redundant_index_drops,
    )


def run_migrations_offline() -> None:
    """`alembic upgrade head --sql` → prints the SQL instead of running it (for review / DBA)."""
    _configure(url=_url())
    with context.begin_transaction():
        context.run_migrations()


def _run_sync(connection: Connection) -> None:
    _configure(connection=connection)
    with context.begin_transaction():
        context.run_migrations()


async def run_migrations_online() -> None:
    engine = create_async_engine(_url(), poolclass=pool.NullPool)
    async with engine.connect() as connection:
        await connection.run_sync(_run_sync)
    await engine.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    asyncio.run(run_migrations_online())
