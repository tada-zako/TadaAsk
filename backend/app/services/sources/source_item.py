from dataclasses import dataclass

from loguru import logger

from app.crud import SourceCRUD
from app.db.models import Source, SourceItem
from app.storage import FileDownloadTarget, FileStorage
from app.core.constants import SourceItemProcessStatus, SourceType
from app.core.exceptions import (
    SourceItemDeleteConflictError,
    SourceItemDownloadUnsupportedError,
)


@dataclass
class SourceItemDownloadInfo:
    """Source item 下载信息"""

    target: FileDownloadTarget
    filename: str


class SourceItemService:
    """SourceItem 操作 service"""

    def __init__(
        self,
        *,
        source_crud: SourceCRUD,
        file_storage: FileStorage,
    ):
        self.source_crud = source_crud
        self.file_storage = file_storage

    async def rename_source_item(
        self,
        *,
        source: Source,
        source_item: SourceItem,
        title: str,
    ) -> SourceItem:
        """重命名 SourceItem 展示字段，不修改 storage_key 或物理文件。"""
        # local file 类型 source 额外修改 filename 字段
        filename = title if source.source_type == SourceType.LOCAL_FILE else None

        renamed_item = await self.source_crud.rename_source_item(
            source_item=source_item,
            title=title,
            filename=filename,
        )
        if renamed_item is None:
            raise SourceItemDeleteConflictError("Source item is being deleted")
        logger.bind(
            source_item_uid=renamed_item.uid,
        ).info("Source item renamed")
        return renamed_item

    async def get_download_info(
        self,
        *,
        source: Source,
        source_item: SourceItem,
    ) -> SourceItemDownloadInfo:
        """获取本地文件下载信息；web crawl 暂不支持下载。"""
        if source_item.status == SourceItemProcessStatus.DELETING:
            raise SourceItemDeleteConflictError("Source item is being deleted")
        if source.source_type != SourceType.LOCAL_FILE:
            # 不支持下载
            raise SourceItemDownloadUnsupportedError(
                "Source item type does not support download"
            )

        if not source_item.storage_key:
            logger.bind(
                source_item_uid=source_item.uid,
            ).warning("Source item file is missing")
            raise FileNotFoundError("Source item file not found")

        try:
            target = await self.file_storage.get_download_target(
                key=source_item.storage_key
            )
        except ValueError as exc:
            logger.bind(
                source_item_uid=source_item.uid,
            ).warning("Source item file is missing")
            raise FileNotFoundError("Source item file not found") from exc

        download_info = SourceItemDownloadInfo(
            target=target,
            filename=source_item.filename or source_item.title,
        )
        logger.bind(
            source_item_uid=source_item.uid,
        ).info("Source item download prepared")
        return download_info
