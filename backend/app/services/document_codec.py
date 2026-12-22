from dataclasses import asdict

from app.core.constants import SourceType
from app.db.schemas import DocumentContentInternal
from app.ingestion.models import ParsedDocument, ParsedSection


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
