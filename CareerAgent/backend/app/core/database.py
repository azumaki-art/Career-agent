import os
from functools import lru_cache

from sqlalchemy import URL
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine


def database_url() -> URL:
    return URL.create(
        "postgresql+asyncpg",
        username=os.environ["POSTGRES_USER"],
        password=os.environ["POSTGRES_PASSWORD"],
        host=os.environ["POSTGRES_HOST"],
        port=int(os.environ.get("POSTGRES_PORT", "5432")),
        database=os.environ["POSTGRES_DB"],
    )


@lru_cache
def session_factory():
    engine = create_async_engine(database_url(), hide_parameters=True)
    return async_sessionmaker(engine, expire_on_commit=False)


async def get_db():
    create_session = session_factory()
    async with create_session() as db:
        yield db
