import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import asdict, dataclass
from pathlib import Path

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.constants import SourceType
from app.crud import SourceCRUD
from app.db.schemas import DocumentContentInternal
from app.ingestion import ParsedDocument, ParsedSection
from app.ingestion.parser import FileParserFactory
from app.storage import FileStorage

from .lifecycle import ACTIVE_STATUSES
from .models import IngestClaim


def encode_document(document: ParsedDocument) -> DocumentContentInternal:
    return DocumentContentInternal(
        content=document.text,
        metadata_json={
            "sections": [asdict(section) for section in document.sections or []],
            "page_boundaries": document.page_boundaries or [],
        },
    )


def decode_document(
    data: DocumentContentInternal, *, title: str, source_type: SourceType
) -> ParsedDocument:
    metadata = data.metadata_json or {}
    return ParsedDocument(
        text=data.content,
        title=title,
        source_type=source_type,
        sections=[ParsedSection(**s) for s in metadata.get("sections") or []] or None,
        page_boundaries=[
            (int(start), int(end))
            for start, end in metadata.get("page_boundaries") or []
        ]
        or None,
    )


@dataclass(frozen=True, kw_only=True)
class DocumentContentService:
    session_factory: async_sessionmaker[AsyncSession]
    file_storage: FileStorage
    file_parser_factory: FileParserFactory

    async def load(self, claim: IngestClaim) -> ParsedDocument | None:
        async with self.session_factory() as session:
            data = await SourceCRUD(session).get_document_content(
                source_item_id=claim.target.source_item_id
            )
        if data is None:
            return None
        return decode_document(data, title=claim.title, source_type=claim.source_type)

    async def prepare_missing(
        self, claim: IngestClaim, *, checkpoint: Callable[[], Awaitable[None]]
    ) -> ParsedDocument:
        if claim.source_type != SourceType.LOCAL_FILE:
            raise ValueError(
                f"Source item {claim.source_item_uid} has no materialized document content"
            )
        filename = claim.target.filename
        if not claim.storage_key or not filename:
            raise ValueError("Local file source item requires storage_key and filename")
        file_bytes = await self.file_storage.load_file(key=claim.storage_key)
        await checkpoint()
        parser = self.file_parser_factory.generate(
            file_type=Path(filename).suffix.lower()
        )
        document = await asyncio.to_thread(
            parser.parse, file_input=file_bytes, filename=filename
        )
        data = encode_document(document)
        async with self.session_factory() as session, session.begin():
            inserted = await SourceCRUD(session).insert_missing_content(
                source_item_id=claim.target.source_item_id,
                source_item_uid=claim.source_item_uid,
                item_hash=claim.item_hash,
                allowed=ACTIVE_STATUSES,
                data=data,
            )
        if inserted:
            return document

        # 解析期间条目或内容可能已变化，重新确认状态后只复用已提交的版本
        await checkpoint()
        existing = await self.load(claim)
        if existing is None:
            raise LookupError(
                f"Content unavailable for source item {claim.source_item_uid}"
            )
        return existing
