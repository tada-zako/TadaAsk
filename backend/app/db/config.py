from alembic import command
from alembic.config import Config
from sqlalchemy import URL, Connection, event
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.core.config import DatabaseConfig, PROJECT_ROOT
from .fts import init_fts_tables

ALEMBIC_INI_PATH = PROJECT_ROOT / "alembic.ini"


def database_url(config: DatabaseConfig) -> URL:
    return URL.create("sqlite+aiosqlite", database=str(config.path))


def enable_sqlite_foreign_keys(dbapi_connection, connection_record):
    """监听 SQLite 连接事件，启用基础运行参数。"""
    cursor = dbapi_connection.cursor()
    # 外键支持
    cursor.execute("PRAGMA foreign_keys=ON")
    # WAL + busy_timeout 缓解 MVP 阶段 SQLite 并发读写互相阻塞的问题
    cursor.execute("PRAGMA journal_mode=WAL")
    cursor.execute("PRAGMA synchronous=NORMAL")
    cursor.execute("PRAGMA busy_timeout=5000")
    cursor.close()


def _run_alembic_upgrade(connection: Connection) -> None:
    config = Config(str(ALEMBIC_INI_PATH))
    config.attributes["configure_logger"] = False
    config.attributes["connection"] = connection
    command.upgrade(config, "head")


class Database:
    def __init__(self, config: DatabaseConfig):
        config.path.parent.mkdir(parents=True, exist_ok=True)
        self.engine = create_async_engine(database_url(config), echo=config.echo)
        event.listen(self.engine.sync_engine, "connect", enable_sqlite_foreign_keys)
        self.session_factory = async_sessionmaker(self.engine, expire_on_commit=False)

    async def migrate(self) -> None:
        async with self.engine.begin() as conn:
            await conn.run_sync(_run_alembic_upgrade)

    async def initialize_fts(self) -> None:
        async with self.engine.begin() as conn:
            await init_fts_tables(conn)

    async def close(self) -> None:
        await self.engine.dispose()
