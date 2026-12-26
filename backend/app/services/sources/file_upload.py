from fastapi import UploadFile
from loguru import logger

from app.storage import FileStorage
from app.db.models import Source
from app.db.schemas import SourceItemRead
from app.crud import SourceCRUD
from app.services.source_file import store_source_file


class SourceItemUploadService:
    def __init__(
        self,
        *,
        source_crud: SourceCRUD,
        file_storage: FileStorage,
    ):
        """具体的参数由依赖注入"""
        self.source_crud = source_crud
        self.file_storage = file_storage

    async def upload_file(
        self,
        *,
        validated_files: list[UploadFile],
        source: Source,
    ) -> list[SourceItemRead]:
        source_items = []
        uploaded_bytes = 0
        for file in validated_files:
            content = await file.read()
            item = await store_source_file(
                file_storage=self.file_storage,
                filename=file.filename or "uploaded_file",
                content=content,
            )
            uploaded_bytes += len(content)
            source_items.append(item)

        created_items = await self.source_crud.add_source_items(
            source=source, items_data=source_items
        )
        logger.bind(
            source_uid=source.uid,
            file_count=len(created_items),
            uploaded_bytes=uploaded_bytes,
        ).info("Source files uploaded")

        return [SourceItemRead.model_validate(item) for item in created_items]
