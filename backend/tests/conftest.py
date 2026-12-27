import asyncio
import os

import asyncpg
import httpx
import pytest
import pytest_asyncio
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

from app.core.config import settings
from app.models import Base
from app.services.youtube_api import YouTubeAPIClient
from fakes import FakeYouTube


# Tests rebuild this database's tables; the development one is never written to.
# Another name lets two runs go on at the same time.
TEST_DATABASE = os.environ.get("TEST_DATABASE", "ctrlvid_test")
TEST_URL = make_url(settings.database_url).set(database=TEST_DATABASE)


async def _prepare_test_database() -> None:
    connection = await asyncpg.connect(
        user=settings.postgres_user,
        password=settings.postgres_password,
        host=settings.database_host,
        port=settings.database_port,
        database=settings.postgres_db,
    )
    try:
        exists = await connection.fetchval(
            "SELECT 1 FROM pg_database WHERE datname = $1", TEST_DATABASE
        )
        if not exists:
            await connection.execute(f'CREATE DATABASE "{TEST_DATABASE}"')
    finally:
        await connection.close()

    engine = create_async_engine(TEST_URL, poolclass=NullPool)
    async with engine.begin() as conn:
        await conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
        await conn.execute(text("CREATE EXTENSION IF NOT EXISTS pg_trgm"))
        await conn.execute(
            text("CREATE EXTENSION IF NOT EXISTS fuzzystrmatch")
        )
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)
    await engine.dispose()


@pytest.fixture(scope="session")
def test_database() -> None:
    try:
        asyncio.run(_prepare_test_database())
    except OSError:
        pytest.skip("PostgreSQL is not running: docker compose up -d db")


@pytest_asyncio.fixture
async def sessions(test_database):
    """Opens sessions that see each other's work, all undone afterwards."""
    engine = create_async_engine(TEST_URL, poolclass=NullPool)

    async with engine.connect() as connection:
        transaction = await connection.begin()

        yield lambda: AsyncSession(
            connection,
            expire_on_commit=False,
            join_transaction_mode="create_savepoint",
        )

        await transaction.rollback()

    await engine.dispose()


@pytest_asyncio.fixture
async def session(sessions):
    async with sessions() as db:
        yield db


@pytest.fixture
def youtube():
    return FakeYouTube()


@pytest_asyncio.fixture
async def client(youtube):
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(youtube)
    ) as http:
        yield YouTubeAPIClient(api_key="test-key", http_client=http)
