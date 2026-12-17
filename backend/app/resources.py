import asyncio
from collections.abc import AsyncGenerator
from contextlib import AsyncExitStack, asynccontextmanager
from dataclasses import dataclass

from app.core.config import DatabaseConfig, StorageConfig
from app.db import Database
from app.rag import VectorDatabase, vector_db_factory
from app.storage import FileStorage, file_storage_factory


@dataclass(frozen=True)
class AppResources:
    database: Database
    file_storage: FileStorage
    vector_db: VectorDatabase


@asynccontextmanager
async def open_resources(
    database: DatabaseConfig, storage: StorageConfig, *, migrate: bool
) -> AsyncGenerator[AppResources]:
    # 每创建一个资源就登记清理动作，后续初始化失败时也按逆序释放
    async with AsyncExitStack() as stack:
        db = Database(database)
        stack.push_async_callback(db.close)
        if migrate:
            await db.migrate()
        await db.initialize_fts()
        files = file_storage_factory(
            storage.file_backend, base_path=storage.upload_path
        )
        vectors = vector_db_factory(storage.vector_backend, path=storage.vector_path)
        # 最后一个 Chroma 客户端关闭时可能等待底层存储和后台线程退出
        stack.push_async_callback(asyncio.to_thread, vectors.close)
        yield AppResources(db, files, vectors)
