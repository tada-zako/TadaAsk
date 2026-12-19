import asyncio
import uuid
from dataclasses import dataclass
from collections.abc import AsyncIterator, Awaitable, Callable

from loguru import logger

from app.ingestion.models import ParsedDocument, ParsedSection
from app.rag.chromadb import VectorDatabase
from app.rag.embedding import EmbeddingProvider
from app.rag.text_splitter import TextChunk, TextSplitter
from app.utils import calculate_text_hash

from .models import IndexChunk, IndexProgress, IndexStage, IndexTarget
from .store import IndexStore


Checkpoint = Callable[[], Awaitable[None]]
EMBEDDING_BATCH_SIZE = 50
RAG_NAMESPACE = uuid.UUID("2fbcbf86-2bb8-4c0c-92b7-c8a4840dbff4")


def generate_vector_id(source_item_id: int, chunk_index: int) -> str:
    return str(uuid.uuid5(RAG_NAMESPACE, f"{source_item_id}_{chunk_index}"))


@dataclass(frozen=True, kw_only=True)
class DocumentIndexer:
    """调用方独占已提交的目标，保持其不可检索，迭代正常结束后再发布"""

    store: IndexStore
    vector_db: VectorDatabase
    text_splitter: TextSplitter
    embedding: EmbeddingProvider
    tokenize_for_index: Callable[[str], str]

    async def index(
        self,
        *,
        target: IndexTarget,
        document: ParsedDocument,
        checkpoint: Checkpoint | None = None,
    ) -> AsyncIterator[IndexProgress]:
        yield IndexProgress(stage=IndexStage.SPLITTING)
        chunks = await self.text_splitter.split_text(
            text=document.text,
            file_path=target.filename or "",
        )

        size = EMBEDDING_BATCH_SIZE
        total = len(chunks)
        logger.bind(chunk_count=total).info("Document split into chunks")
        if not chunks:
            logger.warning("Document produced no indexable chunks")
        batches = (total + size - 1) // size
        yield IndexProgress(stage=IndexStage.PREPARING, total_batches=batches)
        # 消费方处理准备事件期间也可能请求暂停，空文档同样要检查
        if checkpoint is not None:
            await checkpoint()
        await self._clear_previous(target)
        for batch_no, start in enumerate(range(0, total, size), start=1):
            if checkpoint is not None:
                await checkpoint()
            batch = chunks[start : start + size]
            await self._write_batch(target, document, batch, start)
            yield IndexProgress(
                stage=IndexStage.BATCH_WRITTEN,
                completed_batches=batch_no,
                total_batches=batches,
            )

    async def _clear_previous(self, target: IndexTarget) -> None:
        old_ids = await self.store.list_vector_ids(source_item_id=target.source_item_id)
        if old_ids:
            await _run_vector_write(
                self.vector_db.delete_data_from_collection,
                collection_name=target.collection_name,
                ids=old_ids,
            )
        await self.store.delete_chunks(source_item_id=target.source_item_id)

    async def _write_batch(
        self,
        target: IndexTarget,
        document: ParsedDocument,
        batch: list[TextChunk],
        start: int,
    ) -> None:

        texts = [chunk.content for chunk in batch]
        tokens = await asyncio.to_thread(
            lambda: [self.tokenize_for_index(t) for t in texts]
        )
        embeddings = await asyncio.to_thread(self.embedding.embed_documents, texts)
        if len(embeddings) != len(batch):
            raise ValueError(f"Expected {len(batch)} embeddings, got {len(embeddings)}")

        rows = []
        for index, (chunk, token) in enumerate(zip(batch, tokens, strict=True), start):
            section = _section_at(document, chunk.pos)
            rows.append(
                IndexChunk(
                    vector_id=generate_vector_id(target.source_item_id, index),
                    chunk_index=index,
                    chunk_hash=calculate_text_hash(chunk.content),
                    content=chunk.content,
                    tokens=token,
                    pos=chunk.pos,
                    page_number=_page_at(document, chunk.pos),
                    section_header=section.header if section else None,
                    metadata={
                        "anchor": section.anchor,
                        "section_level": section.level,
                        "origin_url": target.origin_url,
                    }
                    if section
                    else None,
                )
            )
        # 先提交映射，即使向量只写入一部分，重试也能清理全部 ID
        await self.store.insert_chunks(
            source_item_id=target.source_item_id, chunks=rows
        )
        await _run_vector_write(
            self.vector_db.add_data_to_collection,
            collection_name=target.collection_name,
            ids=[row.vector_id for row in rows],
            embeddings=embeddings,
            metadatas=[
                {
                    "source_item_id": target.source_item_id,
                    "chunk_index": row.chunk_index,
                }
                for row in rows
            ],
        )


def _section_at(document: ParsedDocument, pos: int) -> ParsedSection | None:
    matched = None
    for section in document.sections or ():
        if section.start > pos:
            break
        matched = section
    return matched


def _page_at(document: ParsedDocument, pos: int) -> int | None:
    for page, (start, end) in enumerate(document.page_boundaries or (), 1):
        if start <= pos < end:
            return page
    return None


async def _run_vector_write(operation: Callable[..., object], **kwargs: object) -> None:
    task = asyncio.create_task(asyncio.to_thread(operation, **kwargs))
    try:
        await asyncio.shield(task)
    except asyncio.CancelledError:
        while not task.done():
            try:
                await asyncio.shield(task)
            except asyncio.CancelledError:
                # 外层再次取消时仍等待同一个任务
                continue
            except Exception:
                # 内部异常在下面统一取出
                break
        if not task.cancelled():
            error = task.exception()
            if error is not None:
                logger.opt(exception=error).error(
                    "Vector write failed during cancellation"
                )
        raise
