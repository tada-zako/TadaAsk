from contextlib import aclosing
from typing import AsyncIterable, Annotated, cast, AsyncIterator

from fastapi import APIRouter, Body, Depends, HTTPException, Path, Request
from fastapi.sse import ServerSentEvent, EventSourceResponse
from loguru import logger
from sqlalchemy import select

from ...deps import (
    SettingsDeps,
    VisitorRateLimiterDeps,
    VisitorQuotaDeps,
    APIKeyCipherDeps,
    ClientIPDeps,
    ChatOrchestratorServiceDeps,
    RAGRetrievalServiceDeps,
    GenerationRegistryDeps,
    SessionFactoryDeps,
)
from ...schemas import VisitorChatRequest, VisitorChatCancelResponse
from app.services.chat import ChatInput, RAGChatPlugin
from app.services.chat.generation_registry import VisitorScope
from app.services.schemas import ChatStreamEvent
from app.providers import FullCompleter, completer_factory, ModelSettings
from app.crud import ProjectCRUD, RAGSearchCRUD
from app.db.models import Provider, ModelProfile, Project, ProjectWidget
from app.rag.search import HybridSearchOptions
from app.db.schemas import (
    ProviderWithModelInternalRead,
    ProviderRead,
    ModelProfileRead,
)
from app.core.exceptions import (
    ChatPolicyError,
    VisitorDailyLimitError,
    VisitorPausedError,
    VisitorRateLimitError,
)
from app.core.constants import ChatSessionType, SearchMode
from app.utils import normalize_origin


router = APIRouter()


def _policy_response(*codes: str) -> dict:
    """开流前的策略错误始终使用 JSON 响应"""
    schema = {
        "type": "object",
        "required": ["detail", "code"],
        "properties": {
            "detail": {"type": "string"},
            "code": {"type": "string", "enum": list(codes)},
        },
    }
    return {"content": {"application/json": {"schema": schema}}}


async def valid_visitor_stream_project(
    session_factory: SessionFactoryDeps,
    project_uid: Annotated[str, Path(..., description="Project UID")],
) -> Project:
    """Visitor stream 专用 project 校验；短事务加载 settings/provider/model。"""
    async with session_factory() as session:
        project_crud = ProjectCRUD(session=session)
        project = await project_crud.get_project_with_settings_by_uid(
            project_uid=project_uid
        )

    # 0. 校验项目是否存在
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")

    # 0.1 校验 settings
    project_settings = project.project_settings
    if not project_settings:
        raise HTTPException(
            status_code=400,
            detail="Visitor settings are not configured for the project.",
        )

    provider = project_settings.visitor_default_provider
    model_profile = project_settings.visitor_default_model_profile

    # 1. 校验项目默认提供商和模型配置是否存在
    if not provider or not model_profile:
        raise HTTPException(
            status_code=400,
            detail="Visitor default provider or model not configured for the project, please check if the project settings are properly initialized.",
        )

    # 1.2 校验默认提供商是否启用
    if not provider.is_enabled:
        raise HTTPException(
            status_code=400,
            detail=f"The default model provider '{provider.name}' is currently disabled.",
        )

    # 2. 校验默认模型配置是否启用
    if not model_profile.is_enabled:
        raise HTTPException(
            status_code=400,
            detail=f"The default model '{model_profile.model}' is currently disabled.",
        )

    return project


VisitorStreamProjectDeps = Annotated[Project, Depends(valid_visitor_stream_project)]


async def valid_visitor_widget(
    request: Request,
    project_uid: Annotated[str, Path(..., description="Project UID")],
    session_factory: SessionFactoryDeps,
    widget_uid: Annotated[str, Path(..., description="Widget UID")],
) -> VisitorScope:
    """验证 visitor 请求中的 widget 是否属于 project 且允许当前 Origin"""
    async with session_factory() as session:
        widget = await session.scalar(
            select(ProjectWidget)
            .join(ProjectWidget.project)
            .where(Project.uid == project_uid, ProjectWidget.uid == widget_uid)
        )

    if not widget:
        raise HTTPException(status_code=404, detail="Project widget not found")

    if not widget.is_enabled:
        # 判断 widget 是否启用
        raise HTTPException(status_code=403, detail="Project widget is disabled")

    if _request_origin(request) != widget.site_origin:
        raise HTTPException(
            status_code=403, detail="Origin is not allowed for this widget"
        )
    return VisitorScope(
        project_uid=project_uid, widget_uid=widget_uid, origin=widget.site_origin
    )


def _request_origin(request: Request) -> str:
    """CORS 只约束浏览器读取响应，实际操作前仍需检查来源"""
    origin = request.headers.get("origin")
    if not origin:
        raise HTTPException(status_code=403, detail="Origin header is required")

    try:
        return normalize_origin(origin)
    except ValueError as exc:
        raise HTTPException(status_code=403, detail="Invalid Origin header") from exc


VisitorScopeDeps = Annotated[VisitorScope, Depends(valid_visitor_widget)]


async def get_visitor_provider_with_model(
    project: VisitorStreamProjectDeps,
    api_key_cipher: APIKeyCipherDeps,
) -> ProviderWithModelInternalRead:
    """
    Visitor: 从 Project 实例中装配 ProviderWithModelInternalRead 实例
    """
    settings = project.project_settings

    provider = cast(Provider, settings.visitor_default_provider)
    model_profile = cast(ModelProfile, settings.visitor_default_model_profile)

    # 1. 解密 API Key
    decrypted_api_key = None
    if provider.encrypted_api_key:
        decrypted_api_key = api_key_cipher.decrypt(provider.encrypted_api_key)

    # 2. 将 ORM 数据转为 Pydantic 读取模型
    provider_dict = ProviderRead.model_validate(provider).model_dump()
    provider_dict["api_key"] = decrypted_api_key
    provider_dict["model_profile"] = ModelProfileRead.model_validate(model_profile)

    # 3. 创建 Pydantic 内部实例
    return ProviderWithModelInternalRead.model_validate(provider_dict)


async def get_visitor_completer(
    provider_with_model: Annotated[
        ProviderWithModelInternalRead, Depends(get_visitor_provider_with_model)
    ],
) -> FullCompleter:
    """Visitor: 基于 ProviderWithModelInternalRead 实例构建 FullCompleter 实例"""
    return completer_factory(provider_with_model=provider_with_model)


async def get_visitor_model_settings(
    settings: SettingsDeps,
    project: VisitorStreamProjectDeps,
    provider_with_model: Annotated[
        ProviderWithModelInternalRead, Depends(get_visitor_provider_with_model)
    ],
) -> ModelSettings:
    """Visitor: 从 ProviderWithModelInternalRead 实例创建 ModelSettings 实例"""
    return ModelSettings.for_visitor_chat(
        settings=settings,
        project_settings=project.project_settings,
        profile=provider_with_model.model_profile,
    )


async def get_rag_plugin(
    project: VisitorStreamProjectDeps,
    session_factory: SessionFactoryDeps,
    rag_retrieval: RAGRetrievalServiceDeps,
    provider_with_model: Annotated[
        ProviderWithModelInternalRead, Depends(get_visitor_provider_with_model)
    ],
) -> RAGChatPlugin | None:
    """根据项目配置动态生成 RAGChatPlugin"""
    settings = project.project_settings
    if not settings.visitor_rag_enabled:
        logger.debug("RAG disabled for visitor chat")
        return None

    # Options 策略检查和调整
    # 如果 model 不支持 structured：
    # - standalone rewriter 自动降级
    # - SearchMode.ADAPTIVE 降级为 SearchMode.FAST
    # - SearchMode.FULL 模式报错
    rag_options = HybridSearchOptions(
        mode=settings.rag_mode,
        top_k=settings.rag_top_k,
        rerank_enabled=settings.rag_rerank_enabled,
        fts_k=settings.rag_fts_k,
        vector_k=settings.rag_vector_k,
        rerank_k=settings.rag_rerank_k,
        max_alternative_queries=settings.rag_max_alternative_queries,
        max_keywords=settings.rag_max_keywords,
    )
    standalone_enabled = settings.rag_standalone_enabled

    if not provider_with_model.model_profile.supports_structured:
        standalone_enabled = False

        if rag_options.mode == SearchMode.ADAPTIVE:
            rag_options.mode = SearchMode.FAST
        elif rag_options.mode == SearchMode.FULL:
            raise HTTPException(
                status_code=400,
                detail="Model does not support structured output, cannot use FULL search mode",
            )

    async with session_factory() as session:
        rag_search_crud = RAGSearchCRUD(session=session)
        sources = await rag_search_crud.resolve_visitor_search_sources(
            project_id=project.id
        )

        if not sources:
            raise HTTPException(
                status_code=400, detail="No valid sources found for RAG chat"
            )

        return RAGChatPlugin(
            rag_retrieval=rag_retrieval,
            sources=sources,
            rag_options=rag_options,
            standalone_enabled=standalone_enabled,
        )


async def get_visitor_chat_request(
    chat_request: Annotated[
        VisitorChatRequest, Body(..., description="VisitorChatRequest 请求体")
    ],
    scope: VisitorScopeDeps,
    settings: SettingsDeps,
    client_ip: ClientIPDeps,
    rate_limiter: VisitorRateLimiterDeps,
) -> VisitorChatRequest:
    """验证来源后检查暂停状态和短期限制，避免提前装配模型"""
    if not settings.visitor_chat_enabled:
        raise VisitorPausedError()
    await rate_limiter.check_request(
        ip=client_ip or "unknown", project_uid=scope.project_uid
    )
    if len(chat_request.message) > settings.visitor_message_max_chars:
        raise HTTPException(status_code=413, detail="Visitor message is too large.")
    return chat_request


async def admit_visitor_stream(
    chat_request: Annotated[VisitorChatRequest, Depends(get_visitor_chat_request)],
    scope: VisitorScopeDeps,
    settings: SettingsDeps,
    client_ip: ClientIPDeps,
    quota: VisitorQuotaDeps,
    rate_limiter: VisitorRateLimiterDeps,
    project: VisitorStreamProjectDeps,
    completer: Annotated[FullCompleter, Depends(get_visitor_completer)],
    provider_with_model: Annotated[
        ProviderWithModelInternalRead, Depends(get_visitor_provider_with_model)
    ],
    chat_service: ChatOrchestratorServiceDeps,
    model_settings: Annotated[ModelSettings, Depends(get_visitor_model_settings)],
    rag_plugin: Annotated[RAGChatPlugin | None, Depends(get_rag_plugin)],
) -> AsyncIterator[AsyncIterable[ChatStreamEvent]]:
    """所有前置校验通过后才占用租约和日次数，拒绝必须发生在 SSE 开流前"""
    lease = await rate_limiter.acquire_stream(
        ip=client_ip or "unknown", project_uid=project.uid
    )
    try:
        limit = settings.visitor_requests_per_ip_per_day
        if limit is not None:
            if client_ip is None:
                logger.warning("Visitor quota requires a valid client IP")
                raise ChatPolicyError()
            await quota.accept(ip=client_ip, limit=limit)

        # 只创建异步生成器，交给 SSE 响应迭代时才开始问答
        events = chat_service.stream_rag_chat(
            project=project,
            chat_input=ChatInput(
                message=chat_request.message,
                chat_session_uid=chat_request.chat_session_uid,
            ),
            completer=completer,
            provider_with_model=provider_with_model,
            requester_type=ChatSessionType.VISITOR,
            visitor_scope=scope,
            model_settings=model_settings,
            rag_plugin=rag_plugin,
        )
        async with aclosing(events):
            yield events
    finally:
        await rate_limiter.release_stream(lease)


@router.post(
    "/project/{project_uid}/widget/{widget_uid}/chat/stream",
    response_class=EventSourceResponse,
    responses={
        429: _policy_response(VisitorRateLimitError.code, VisitorDailyLimitError.code),
        503: _policy_response(VisitorPausedError.code, ChatPolicyError.code),
    },
    tags=["SSE"],
)
async def stream_chat(
    events: Annotated[AsyncIterable[ChatStreamEvent], Depends(admit_visitor_stream)],
) -> AsyncIterable[ServerSentEvent]:
    """Visitor 侧的流式对话接口"""
    async for event in events:
        yield ServerSentEvent(
            event=event.event,
            data=event.model_dump(
                exclude={"event"},
                by_alias=True,
                mode="json",
            ),
        )


@router.post(
    "/project/{project_uid}/widget/{widget_uid}/generation/{generation_uid}/cancel",
    response_model=VisitorChatCancelResponse,
    responses={429: _policy_response(VisitorRateLimitError.code)},
)
async def cancel_visitor_generation(
    request: Request,
    client_ip: ClientIPDeps,
    rate_limiter: VisitorRateLimiterDeps,
    generation_registry: GenerationRegistryDeps,
    generation_uid: Annotated[str, Path(..., description="生成任务 UID")],
    project_uid: Annotated[str, Path(..., description="Project UID")],
    widget_uid: Annotated[str, Path(..., description="Widget UID")],
):
    """取消 visitor 侧活跃 LLM 生成；已结束时幂等 no-op"""
    origin = _request_origin(request)
    scope = generation_registry.cancel_scope(generation_uid, project_uid, widget_uid)
    if scope and origin != scope.origin:
        raise HTTPException(
            status_code=403, detail="Origin is not allowed for this widget"
        )
    await rate_limiter.check_request(
        ip=client_ip or "unknown",
        project_uid=scope.project_uid if scope else None,
        cancel=True,
    )
    return VisitorChatCancelResponse(
        widget_uid=widget_uid,
        generation_uid=generation_uid,
        cancelled=scope is not None
        and generation_registry.cancel_visitor(generation_uid, scope),
    )
