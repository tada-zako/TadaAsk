from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Self

from app.core.config import Settings
from app.rag import (
    QueryExpander,
    SQLiteFTSProvider,
    TokenAwareTextSplitter,
    embedding_provider_factory,
    rerank_provider_factory,
)
from app.rag.indexing import DocumentIndexer
from app.rag.search import HybridSearch
from app.rag.storage import SQLiteIndexStore, SQLiteSearchReader
from app.rag.utils import JiebaFTSTokenizer
from app.resources import AppResources, open_resources
from app.utils import EmbeddingTokenizer, embedding_tokenizer_factory


@dataclass(frozen=True, kw_only=True)
class RAGRuntime:
    """供可信进程内调用方在工作区有效期内索引和检索。

    启动时同步加载模型和分词器，按工作区复用。调用方负责限定检索范围，
    在首次建源时创建向量集合，后续复用原集合，缺失时不能静默补建。
    IndexTarget 的条目 ID 和集合名须对应同一工作区内的条目及其来源。
    调用方须独占已提交且不可检索的条目，索引器不校验权限或发布资格。

    片段映射先于向量提交。即使已收到末批进度，也须等索引迭代正常结束，
    再由调用方按身份、版本和状态条件发布。异常、取消或提前停止时不发布。
    释放资源前须结束相关任务，提前停止索引时关闭异步生成器。
    取消检索后须等待任务退出，让在途向量查询完成。
    """

    resources: AppResources
    embedding_tokenizer: EmbeddingTokenizer
    indexer: DocumentIndexer
    searcher: HybridSearch

    @classmethod
    @asynccontextmanager
    async def open(cls, *, settings: Settings, migrate: bool) -> AsyncIterator[Self]:
        """打开可写工作区，仅在上下文内使用，退出时依次关闭向量库和数据库。

        新库须迁移。兼容的已有库可跳过迁移，仍会初始化全文索引。
        """
        async with open_resources(
            settings.database_config(), settings.storage_config(), migrate=migrate
        ) as resources:
            yield cls.from_resources(settings=settings, resources=resources)

    @classmethod
    def from_resources(cls, *, settings: Settings, resources: AppResources) -> Self:
        """借用已初始化的工作区，使用期限和关闭时机由资源所有者管理"""
        sessions = resources.database.session_factory
        tokenizer = embedding_tokenizer_factory(
            embedding_mode=settings.embedding_backend,
            model_name=settings.embedding_model_name,
            cache_dir=settings.hf_hub_cache_dir,
        )
        splitter = TokenAwareTextSplitter(
            tokenizer=tokenizer,
            chunk_tokens=settings.chunk_size_tokens,
            overlap_tokens=settings.chunk_overlap_tokens,
            window_tokens=settings.chunk_window_tokens,
            splitter_strategy="ast",
        )
        fts = SQLiteFTSProvider(tokenizer=JiebaFTSTokenizer())
        embedding = embedding_provider_factory(settings)
        rerank = rerank_provider_factory(settings)
        return cls(
            resources=resources,
            embedding_tokenizer=tokenizer,
            indexer=DocumentIndexer(
                store=SQLiteIndexStore(session_factory=sessions),
                vector_db=resources.vector_db,
                text_splitter=splitter,
                embedding=embedding,
                tokenize_for_index=fts.tokenize_for_index,
            ),
            searcher=HybridSearch(
                reader=SQLiteSearchReader(session_factory=sessions, fts_provider=fts),
                vector_db=resources.vector_db,
                query_expander=QueryExpander(),
                embedding=embedding,
                rerank_provider=rerank,
            ),
        )
