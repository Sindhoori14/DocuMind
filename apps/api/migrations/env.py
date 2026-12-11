"""Alembic async migration environment supporting concurrent index autocommit blocks."""

from __future__ import annotations

import asyncio
from logging.config import fileConfig

from alembic import context
from sqlalchemy import pool
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import async_engine_from_config

from app.audit.models import AuditLog, ExternalDelivery, OutboxEvent, ProcessedEvent  # noqa: F401
from app.auth.models import RefreshToken, User  # noqa: F401
from app.core.config import get_settings
from app.core.models import Base
from app.documents.models import (  # noqa: F401
    Collection,
    ContentArtifact,
    Document,
    DocumentCollection,
    DocumentVersion,
)
from app.ingestion.models import IngestionJob  # noqa: F401
from app.rbac.models import Permission, Role, RolePermission  # noqa: F401
from app.tenancy.models import Organization, OrganizationMembership  # noqa: F401
from app.users.models import Invitation  # noqa: F401
from app.workspaces.models import Workspace, WorkspaceMembership  # noqa: F401

config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata


def get_migration_url() -> str:
    return get_settings().database_migrator_url


def run_migrations_offline() -> None:
    """Run migrations in offline mode emitting SQL scripts."""
    url = get_migration_url()
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()


def do_run_migrations(connection: Connection) -> None:
    context.configure(connection=connection, target_metadata=target_metadata)
    with context.begin_transaction():
        context.run_migrations()


async def run_async_migrations() -> None:
    configuration = config.get_section(config.config_ini_section, {})
    configuration["sqlalchemy.url"] = get_migration_url()
    connectable = async_engine_from_config(
        configuration,
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )
    async with connectable.connect() as connection:
        await connection.run_sync(do_run_migrations)
    await connectable.dispose()


def run_migrations_online() -> None:
    asyncio.run(run_async_migrations())


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
