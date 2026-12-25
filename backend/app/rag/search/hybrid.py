import asyncio
import time
from collections.abc import Coroutine, Sequence
from dataclasses import dataclass
from typing import Any, Literal

import numpy as np
from loguru import logger
from numpy.typing import NDArray

from app.core.constants import SearchMode
from app.providers import StructuredCompleter
from app.rag.chromadb import VectorDatabase, VectorQueryResult
from app.rag.embedding import EmbeddingProvider
from app.rag.fts import FTSResult
from app.rag.query_expand import QueryExpander
from app.rag.rerank import RerankProvider
from app.utils.async_tasks import wait_for_storage
from .models import (
    HybridSearchOptions,
    RawSearchConfidence,
    SearchDebugInfo,
    SearchHit,
    SearchResult,
    SearchSourceRef,
)
from .reader import SearchReader
from .track_latency import track_latency


@dataclass
class RankedList:
    chunk_ids: list[int]
    weight: float = 1.0


class HybridSearch:
    def __init__(
        self,
        *,
        reader: SearchReader,
        vector_db: VectorDatabase,
        query_expander: QueryExpander,
        embedding: EmbeddingProvider,
        rerank_provider: RerankProvider,
    ) -> None:
        self.reader = reader
        self.vector_db = vector_db
        self.query_expander = query_expander
        self.embedding = embedding
        self.rerank_provider = rerank_provider

    def _rrf_merge(
        self,
        ranked_lists: list[RankedList],
        k: int = 60,
        limit: int | None = None,
    ) -> list[tuple[int, float]]:
        scores: dict[int, float] = {}
        for ranked in ranked_lists:
            for rank, chunk_id in enumerate(ranked.chunk_ids, start=1):
                if chunk_id == -1:
                    continue
                scores[chunk_id] = scores.get(chunk_id, 0.0) + ranked.weight / (
                    k + rank
                )
        ordered = sorted(scores.items(), key=lambda pair: pair[1], reverse=True)
        return ordered[:limit] if limit else ordered

    async def _vector_search_sources(
        self,
        *,
        sources: list[SearchSourceRef],
        query_embedding: NDArray[np.float32],
        top_k: int,
        concurrency: int = 6,
    ) -> list[VectorQueryResult]:
        semaphore = asyncio.Semaphore(concurrency)

        async def query_one_source(source: SearchSourceRef) -> list[VectorQueryResult]:
            async with semaphore:
                try:
                    return await wait_for_storage(
                        asyncio.to_thread(
                            self.vector_db.query_collection,
                            collection_name=source.collection_name,
                            query_embedding=query_embedding,
                            top_k=top_k,
                            where={"source_item_id": {"$in": source.source_item_ids}},
                        )
                    )
                except Exception:
                    logger.warning("Skipping failed vector collection query")
                    return []

        # 取消时一并停止排队任务，等所有在途查询退出后才允许调用方关闭向量库
        async with asyncio.TaskGroup() as group:
            tasks = [group.create_task(query_one_source(source)) for source in sources]
        return [item for task in tasks for item in task.result()]

    async def _recall(
        self,
        *,
        phase: Literal["raw", "full"],
        texts: list[str],
        fts: Coroutine[Any, Any, list[FTSResult]],
        sources: list[SearchSourceRef],
        source_item_ids: list[int],
        options: HybridSearchOptions,
        debug: SearchDebugInfo | None,
    ) -> tuple[list[int], list[list[int]]]:
        """并行召回全文和向量候选，按查询顺序保留各路排名"""
        fts_task = asyncio.create_task(fts)
        embeddings = [
            asyncio.create_task(asyncio.to_thread(self.embedding.embed_query, text))
            for text in texts
        ]
        vectors = []
        try:
            async with track_latency(debug, f"{phase}_embedding"):
                query_embeddings = await asyncio.gather(*embeddings)
            vectors = [
                asyncio.create_task(
                    self._vector_search_sources(
                        sources=sources,
                        query_embedding=embedding,
                        top_k=options.vector_k,
                        concurrency=options.vector_search_concurrency,
                    )
                )
                for embedding in query_embeddings
            ]
            fts_results = await fts_task
            async with track_latency(debug, f"{phase}_vector_search"):
                groups = await asyncio.gather(*vectors)
        except BaseException:
            # 只清理本轮任务，保留调用方需要处理的原始异常
            tasks = [fts_task, *embeddings, *vectors]
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            raise

        mapping = await self.reader.get_chunk_ids_by_vector_ids(
            vector_ids=[r.vector_id for group in groups for r in group],
            source_item_ids=source_item_ids,
        )
        # 未映射的向量仍占用名次
        return [r.chunk_id for r in fts_results], [
            [mapping.get(r.vector_id, -1) for r in group] for group in groups
        ]

    async def _rrf_fetch_and_rerank(
        self,
        *,
        query: str,
        ranked_lists: list[RankedList],
        source_item_ids: list[int],
        options: HybridSearchOptions,
    ) -> list[SearchHit]:
        """按融合排名限制回读数量，再对可见片段重排和过滤"""
        candidate_limit = max(options.rerank_k, options.top_k)
        rrf_results = self._rrf_merge(
            ranked_lists,
            k=options.rrf_k,
            limit=candidate_limit,
        )
        if not rrf_results:
            return []

        scores = dict(rrf_results)
        ranked_hits = await self.reader.get_ranked_results_by_chunk_ids(
            chunk_ids=list(scores),
            source_item_ids=source_item_ids,
        )

        if not ranked_hits:
            return []

        if options.rerank_enabled:
            rerank_scores = await asyncio.to_thread(
                self.rerank_provider.rerank,
                query=query,
                documents=[hit.content for hit in ranked_hits],
            )
        else:
            rerank_scores = [None] * len(ranked_hits)

        filtered_hits: list[SearchHit] = []
        for hit, rerank_score in zip(ranked_hits, rerank_scores, strict=True):
            hit.rrf_score = scores[hit.chunk_id]
            hit.rerank_score = rerank_score
            if (
                hit.rerank_score is not None
                and options.min_rerank_score is not None
                and hit.rerank_score < options.min_rerank_score
            ):
                continue

            if (
                hit.rerank_score is None
                and options.min_rrf_score is not None
                and hit.rrf_score < options.min_rrf_score
            ):
                continue

            filtered_hits.append(hit)

        sorted_hits = sorted(
            filtered_hits,
            key=lambda x: (
                x.rerank_score if x.rerank_score is not None else float("-inf"),
                x.rrf_score if x.rrf_score is not None else float("-inf"),
            ),
            reverse=True,
        )

        if options.rerank_enabled:
            logger.bind(
                candidate_count=len(ranked_hits),
                passed_filter_count=len(sorted_hits),
                result_count=min(len(sorted_hits), options.top_k),
            ).info("RAG candidates reranked")

        return sorted_hits[: options.top_k]

    def _estimate_confidence(
        self,
        *,
        fts_chunk_ids: list[int],
        vector_chunk_ids: list[int],
        raw_hits: list[SearchHit],
    ) -> RawSearchConfidence:
        common = set(fts_chunk_ids) & (set(vector_chunk_ids) - {-1})
        hits = {hit.chunk_id for hit in raw_hits}
        return RawSearchConfidence(
            hit_count=len(hits),
            common_overlap_count=len(common),
            rerank_overlap_count=len(common & hits),
        )

    def _is_confident_enough(
        self,
        confidence: RawSearchConfidence,
        options: HybridSearchOptions,
    ) -> bool:
        return (
            confidence.hit_count >= options.min_candidates
            and confidence.common_overlap_count >= options.min_common_overlap
            and confidence.rerank_overlap_count >= options.min_rerank_overlap
        )

    async def _raw_hybrid_search(
        self,
        *,
        query: str,
        sources: list[SearchSourceRef],
        source_item_ids: list[int],
        options: HybridSearchOptions,
        debug: SearchDebugInfo | None = None,
    ) -> tuple[list[RankedList], list[SearchHit]]:
        fts_ids, vector_groups = await self._recall(
            phase="raw",
            texts=[query],
            sources=sources,
            source_item_ids=source_item_ids,
            fts=self.reader.semantic_search(
                query=query, source_item_ids=source_item_ids, limit=options.fts_k
            ),
            options=options,
            debug=debug,
        )
        ranked_lists = [RankedList(fts_ids), RankedList(vector_groups[0])]
        hit_results = await self._rrf_fetch_and_rerank(
            source_item_ids=source_item_ids,
            query=query,
            ranked_lists=ranked_lists,
            options=options,
        )

        if debug is not None:
            debug.candidate_counts.update(
                {
                    "raw_fts": len(fts_ids),
                    "raw_vector": len(vector_groups[0]),
                    "raw_final": len(hit_results),
                }
            )

        return ranked_lists, hit_results

    async def _full_hybrid_search(
        self,
        *,
        query: str,
        sources: list[SearchSourceRef],
        source_item_ids: list[int],
        raw_ranked_lists: list[RankedList],
        options: HybridSearchOptions,
        completer: StructuredCompleter,
        debug: SearchDebugInfo | None = None,
    ) -> list[SearchHit]:
        expanded_query = await self.query_expander.expand_query(
            query=query,
            max_keywords=options.max_keywords,
            max_alternative_queries=options.max_alternative_queries,
            completer=completer,
        )
        logger.bind(
            keyword_count=len(expanded_query.keywords),
            alternative_query_count=len(expanded_query.alternative_queries),
            hyde_generated=bool(expanded_query.hypothetical_document),
        ).info("RAG search query expansion completed")

        fts_ids, vector_groups = await self._recall(
            phase="full",
            texts=[
                expanded_query.hypothetical_document,
                *expanded_query.alternative_queries,
            ],
            sources=sources,
            source_item_ids=source_item_ids,
            fts=self.reader.keywords_search(
                lex_queries=expanded_query.keywords,
                source_item_ids=source_item_ids,
                limit=options.fts_k,
            ),
            options=options,
            debug=debug,
        )
        hyde, *alternatives = vector_groups
        all_ranked_lists = [
            *raw_ranked_lists,
            RankedList(fts_ids, weight=0.9),
            RankedList(hyde, weight=0.8),
            *(RankedList(ids, weight=0.7) for ids in alternatives),
        ]
        hit_results = await self._rrf_fetch_and_rerank(
            source_item_ids=source_item_ids,
            query=query,
            ranked_lists=all_ranked_lists,
            options=options,
        )

        if debug is not None:
            debug.expanded_queries = expanded_query.model_copy(deep=True)
            debug.candidate_counts.update(
                {
                    "full_fts": len(fts_ids),
                    "full_vector": sum(map(len, vector_groups)),
                    "full_final": len(hit_results),
                }
            )

        return hit_results

    async def search(
        self,
        *,
        query: str,
        sources: Sequence[SearchSourceRef],
        options: HybridSearchOptions,
        completer: StructuredCompleter | None = None,
        enable_debug: bool = False,
    ) -> SearchResult:
        active = [source for source in sources if source.source_item_ids]
        if not active:
            return SearchResult(hits=[], execution_mode=None)

        started_at = time.perf_counter()
        item_ids = [item for source in active for item in source.source_item_ids]
        debug = SearchDebugInfo() if enable_debug else None
        ranked_lists, hits = await self._raw_hybrid_search(
            query=query,
            sources=active,
            source_item_ids=item_ids,
            options=options,
            debug=debug,
        )
        fts, vector = ranked_lists
        logger.bind(
            fts_candidate_count=len(fts.chunk_ids),
            vector_candidate_count=len(vector.chunk_ids),
            result_count=len(hits),
        ).info("Raw RAG search completed")

        mode = options.mode
        if mode != SearchMode.FAST:
            confidence = self._estimate_confidence(
                fts_chunk_ids=fts.chunk_ids,
                vector_chunk_ids=vector.chunk_ids,
                raw_hits=hits,
            )
            if debug is not None:
                debug.confidence = confidence
            if mode == SearchMode.ADAPTIVE and not self._is_confident_enough(
                confidence, options
            ):
                mode = SearchMode.FULL

        if mode == SearchMode.FULL:
            if completer is None:
                raise ValueError("Query expansion requires a structured completer")
            hits = await self._full_hybrid_search(
                query=query,
                sources=active,
                source_item_ids=item_ids,
                raw_ranked_lists=ranked_lists,
                options=options,
                completer=completer,
                debug=debug,
            )

        logger.bind(
            raw_mode=options.mode.value,
            execution_mode=mode.value,
            result_count=len(hits),
            duration_ms=round((time.perf_counter() - started_at) * 1000, 3),
        ).info("RAG search completed")
        return SearchResult(hits, mode, debug)
