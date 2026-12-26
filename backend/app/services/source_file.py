from pathlib import Path
from uuid import uuid4

from app.db.schemas import SourceItemInternal
from app.storage import FileStorage
from app.utils import calculate_file_hash


async def store_source_file(
    *, file_storage: FileStorage, filename: str, content: bytes
) -> SourceItemInternal:
    """保存原件并返回待入库的条目，同名同内容也独占存储对象"""
    digest = calculate_file_hash(content)
    key = f"{digest[:2]}/{digest}_{uuid4().hex}{Path(filename).suffix.lower()}"
    await file_storage.save_file(key=key, content=content)
    return SourceItemInternal(
        item_key=key,
        title=filename,
        filename=filename,
        storage_key=key,
        item_hash=digest,
    )
