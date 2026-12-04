import asyncio
import os
import sys
from collections.abc import AsyncIterator

import pytest
from pydantic import SecretStr
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
)

from codeguard.db.database import create_database_engine

EXPECTED_DATABASE = "codeguard_test"
EXPECTED_REVISION = "7b204988907e"

REQUIRED_TABLES = {
    "repositories",
    "pull_requests",
    "analyses",
    "findings",
    "ai_review_assessments",
    "webhook_review_deliveries",
    "webhook_jobs",
    "alembic_version",
}


def pytest_asyncio_loop_factories(config, item):
    """Use a psycopg-compatible event loop for Windows integration tests."""
    if sys.platform == "win32":
        return {
            "windows-selector": asyncio.SelectorEventLoop,
        }

    return {
        "default": asyncio.new_event_loop,
    }


@pytest.fixture
async def postgres_engine() -> AsyncIterator[AsyncEngine]:
    """Connect only to the verified local PostgreSQL test database."""

    database_url = os.environ.get("CODEGUARD_TEST_DATABASE_URL")

    if not database_url:
        pytest.skip("CODEGUARD_TEST_DATABASE_URL is not configured.")

    try:
        url = make_url(database_url)
    except Exception:
        pytest.fail("Test database URL is invalid.")

    if (
        url.drivername != "postgresql+psycopg"
        or url.database != EXPECTED_DATABASE
        or url.host != "127.0.0.1"
        or url.port != 5434
    ):
        pytest.fail("Unexpected PostgreSQL test database target.")

    engine = create_database_engine(SecretStr(database_url))

    try:
        async with engine.connect() as connection:
            database_name = await connection.scalar(text("SELECT current_database()"))
            if database_name != EXPECTED_DATABASE:
                pytest.fail("Connected to an unexpected database.")

            revision = await connection.scalar(
                text("SELECT version_num FROM alembic_version")
            )
            if revision != EXPECTED_REVISION:
                pytest.fail("Test database migration revision is incorrect.")

            result = await connection.execute(
                text("SELECT tablename FROM pg_tables WHERE schemaname = 'public'")
            )
            missing = REQUIRED_TABLES - set(result.scalars().all())

            if missing:
                pytest.fail(f"Missing database tables: {sorted(missing)}")

        yield engine

    finally:
        await engine.dispose()


@pytest.fixture
async def postgres_session(
    postgres_engine: AsyncEngine,
) -> AsyncIterator[AsyncSession]:
    """Provide an isolated database session for one test."""

    async with postgres_engine.connect() as connection:
        outer_transaction = await connection.begin()

        factory = async_sessionmaker(
            bind=connection,
            class_=AsyncSession,
            expire_on_commit=False,
            join_transaction_mode="create_savepoint",
        )

        try:
            async with factory() as session:
                yield session
        finally:
            if outer_transaction.is_active:
                await outer_transaction.rollback()
