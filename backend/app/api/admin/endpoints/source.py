from pathlib import Path
from typing import Annotated

from fastapi import (
    APIRouter,
    UploadFile,
    Depends,
    Query,
    Path as FastAPIPath,
    Body,
    HTTPException,
    status,
)
from fastapi.responses import FileResponse, RedirectResponse
from sqlalchemy.exc import IntegrityError

from ...deps import (
    SettingsDeps,
    SourceCRUDeps,
    SourceServiceDeps,
    SourceItemServiceDeps,
    SourceItemDeletionServiceDeps,
    SourceItemUploadServiceDeps,
    WebCrawlSyncServiceDeps,
    SourceItemIndexingServiceDeps,
    RAGJobManagerDeps,
)
from ...schemas import (
    IngestPausedResponse,
    SourceDeleteResponse,
    SourceItemDeleteResponse,
    RAGJobStartResponse,
    RAGJobRead,
    ActiveRAGJobsResponse,
)
from app.db.models import Source, SourceItem
from app.db.schemas import (
    SourceCreate,
    SourceRead,
    SourceUpdate,
    SourceItemRenameRequest,
    SourceItemRead,
    WebCrawlConfig,
)
from app.core.constants import (
    ALLOWED_FILE_TYPES,
    SourceItemProcessStatus,
    SourceType,
    RAGJobType,
)
from app.core.exceptions import (
    RAGJobConflictError,
    IngestSourceMissing,
    SourceCreateStorageError,
    SourceCreateValidationError,
    SourceCreateConflictError,
    SourceDeleteStorageError,
    SourceUpdateConflictError,
    SourceUpdateValidationError,
    SourceItemDeleteConflictError,
    SourceItemMissingError,
    SourceItemDownloadUnsupportedError,
)
from app.services.sources.web_crawl import SourceRef


# 相关配置
MAX_INGEST_SOURCE_ITEMS = 10  # 每次 ingest 的最大数据项数量


router = APIRouter()
deletion_router = APIRouter()


async def _start_job(manager: RAGJobManagerDeps, **kwargs):
    try:
        return await manager.start_job(**kwargs)
    except RAGJobConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


def _conflict_response(description: str, *reasons: str) -> dict:
    detail: dict[str, object] = {"type": "string"}
    if reasons:
        detail["enum"] = list(reasons)
    return {
        409: {
            "description": description,
            "content": {
                "application/json": {
                    "schema": {
                        "type": "object",
                        "required": ["detail"],
                        "properties": {"detail": detail},
                    }
                }
            },
        }
    }


# ===============================
# 依赖函数
# ===============================
def valid_files(settings: SettingsDeps, files: list[UploadFile]) -> list[UploadFile]:
    """
    验证上传的文件列表，过滤掉不合法的文件并返回合法文件列表
    验证策略：
        1. 过滤掉文件名为空的文件
        2. 验证文件类型是否合法（根据扩展名）
        3. 验证文件大小是否超过限制
        4. 验证文件数量是否超过限制
    返回合法的文件列表
    """
    validated_files: list[UploadFile] = []

    for file in files:
        # 1. 过滤空文件名
        if not file.filename:
            continue

        # 2. 检验后缀名合法性
        ext = Path(file.filename).suffix.lower()
        if ext not in ALLOWED_FILE_TYPES:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"File type '{ext}' is not supported",
            )

        # 3. 校验文件大小
        file_size = file.size or 0
        if file_size > settings.max_file_size:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"File '{file.filename}' exceeds the maximum allowed size of {settings.max_file_size} bytes",
            )

        validated_files.append(file)

    # 4. 校验文件数量
    if len(validated_files) > settings.max_file_count:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Number of uploaded files exceeds the maximum allowed count of {settings.max_file_count}",
        )

    # 5. 如果没有合法文件，抛出异常
    if not validated_files:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="No valid files uploaded"
        )

    return validated_files


async def valid_source(
    source_crud: SourceCRUDeps,
    source_uid: Annotated[str, FastAPIPath(..., description="Source UID")],
) -> Source:
    """验证 source UID 是否有效，返回 source 实例或抛出 HTTPException"""
    source = await source_crud.get_source_by_uid(source_uid=source_uid)
    if not source:
        raise HTTPException(status_code=404, detail="Source not found")
    return source


async def valid_source_uid(
    source_crud: SourceCRUDeps,
    source_uid: Annotated[str, FastAPIPath(..., description="Source UID")],
) -> str:
    """验证 source UID 是否有效，返回 source_uid 或抛出 HTTPException"""
    source = await source_crud.get_source_by_uid(source_uid=source_uid)
    if not source:
        raise HTTPException(status_code=404, detail="Source not found")
    return source_uid


async def valid_source_item(
    source_crud: SourceCRUDeps,
    source: "ValidSourceDeps",
    source_item_uid: Annotated[
        str,
        Body(
            ...,
            alias="itemUid",
            embed=True,
            description="数据项 UID",
        ),
    ],
) -> SourceItem:
    """验证数据项 UID 是否有效，返回数据项实例或抛出 HTTPException"""
    result = await source_crud.get_source_item_by_uid_for_source(
        source_id=source.id, item_uid=source_item_uid
    )

    if not result:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Source item not found",
        )
    return result


async def valid_source_item_from_path(
    source_crud: SourceCRUDeps,
    source: "ValidSourceDeps",
    source_item_uid: Annotated[
        str,
        FastAPIPath(..., description="数据项 UID"),
    ],
) -> SourceItem:
    """验证 path 中的数据项 UID 是否属于当前 source"""
    result = await source_crud.get_source_item_by_uid_for_source(
        source_id=source.id, item_uid=source_item_uid
    )

    if not result:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Source item not found",
        )

    return result


async def valid_source_items(
    source_crud: SourceCRUDeps,
    source: "ValidSourceDeps",
    source_item_uids: Annotated[
        list[str],
        Body(
            ...,
            alias="itemUids",
            embed=True,
            description="数据项 UID 列表",
        ),
    ],
) -> list[SourceItem]:
    """验证数据项 UID 列表，返回数据项实例列表或抛出 HTTPException"""
    if len(source_item_uids) > MAX_INGEST_SOURCE_ITEMS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Number of source items to ingest exceeds the maximum allowed count of {MAX_INGEST_SOURCE_ITEMS}",
        )

    source_item_uids = list(dict.fromkeys(source_item_uids))
    result = await source_crud.get_source_items_by_uids_for_source(
        source_id=source.id, item_uids=source_item_uids
    )

    valid_uids = [item.uid for item in result]
    missing_uids = [uid for uid in source_item_uids if uid not in valid_uids]
    if missing_uids:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Source items not found for UIDs: {missing_uids}",
        )

    return list(result)


async def valid_source_item_uids(
    source_crud: SourceCRUDeps,
    source: "ValidSourceDeps",
    source_item_uids: Annotated[
        list[str],
        Body(
            ...,
            alias="itemUids",
            embed=True,
            description="数据项 UID 列表",
        ),
    ],
) -> list[str]:
    """验证数据项 UID 列表，返回有效的 UID 列表或抛出 HTTPException"""
    if len(source_item_uids) > MAX_INGEST_SOURCE_ITEMS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Number of source items to ingest exceeds the maximum allowed count of {MAX_INGEST_SOURCE_ITEMS}",
        )

    source_item_uids = list(dict.fromkeys(source_item_uids))
    result = await source_crud.get_source_items_by_uids_for_source(
        source_id=source.id, item_uids=source_item_uids
    )

    valid_uids = [item.uid for item in result]
    missing_uids = [uid for uid in source_item_uids if uid not in valid_uids]
    if missing_uids:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Source items not found for UIDs: {missing_uids}",
        )

    return valid_uids


ValidSourceDeps = Annotated[Source, Depends(valid_source)]


def _source_rag_active_group(source_uid: str) -> str:
    """同来源的抓取互斥和条目分配共用分组"""
    return f"source_rag:{source_uid}"


def _ensure_no_active_source_rag_job(
    *,
    source_uid: str,
    rag_job_manager: RAGJobManagerDeps,
) -> None:
    """
    检查目标 source 是否被用于 rag job;
    删除或修改关键配置前，避免和正在运行的 RAG job 互相踩踏
    """
    active_job = next(
        (
            job
            for job in rag_job_manager.list_active_jobs()
            if job.source_uid == source_uid
        ),
        None,
    )
    if active_job:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Source has an active RAG job: {active_job.job_uid}",
        )


# ===============================
# API 端点实现
# ===============================
@router.post("/new", response_model=SourceRead)
async def create_source(
    source_data: Annotated[SourceCreate, Body(..., description="数据源创建信息")],
    source_service: SourceServiceDeps,
):
    try:
        source = await source_service.create_source(source_data=source_data)
    except SourceCreateConflictError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except SourceCreateValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except SourceCreateStorageError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc

    return SourceRead.model_validate(source)


@router.get("/list", response_model=list[SourceRead])
async def list_sources(
    source_crud: SourceCRUDeps,
    limit: Annotated[int, Query(ge=1, le=100)] = 10,
    offset: Annotated[int, Query(ge=0)] = 0,
):
    """
    获取所有数据源列表，支持分页

    Args:
        limit: 分页参数，返回结果的最大数量，默认为 10，范围 1-100
        offset: 分页参数，返回结果的偏移量，默认为 0，必须为非负整数
    """
    sources = await source_crud.list_sources(limit=limit, offset=offset)
    return [SourceRead.model_validate(source) for source in sources]


@router.get("/{source_uid}", response_model=SourceRead)
async def get_source(
    source: ValidSourceDeps,
):
    """获取 source 详情"""
    return SourceRead.model_validate(source)


@router.patch("/{source_uid}", response_model=SourceRead)
async def update_source(
    source: ValidSourceDeps,
    payload: Annotated[SourceUpdate, Body(..., description="Source 更新数据")],
    source_service: SourceServiceDeps,
    rag_job_manager: RAGJobManagerDeps,
):
    """更新 source 基础配置；webCrawlConfig 更新后会重置 source status。"""
    if "web_crawl_config" in payload.model_fields_set:
        # 修改 web crawl config，需要确保 source 未被 rag job 使用
        _ensure_no_active_source_rag_job(
            source_uid=source.uid,
            rag_job_manager=rag_job_manager,
        )

    try:
        updated_source = await source_service.update_source(
            source=source,
            source_data=payload,
        )
    except SourceUpdateConflictError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except SourceUpdateValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except IntegrityError as exc:
        raise HTTPException(
            status_code=400,
            detail="source with the same name already exists",
        ) from exc

    return SourceRead.model_validate(updated_source)


@router.delete("/{source_uid}", response_model=SourceDeleteResponse)
async def delete_source(
    source: ValidSourceDeps,
    source_service: SourceServiceDeps,
    rag_job_manager: RAGJobManagerDeps,
):
    """删除 source，并清理向量集合、本地文件和级联数据库记录。"""
    _ensure_no_active_source_rag_job(
        source_uid=source.uid,
        rag_job_manager=rag_job_manager,
    )

    try:
        result = await source_service.delete_source(source=source)
    except SourceDeleteStorageError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc

    return SourceDeleteResponse(
        source_uid=source.uid,
        deleted_source_item_count=result.deleted_source_item_count,
        file_deleted_count=result.file_deleted_count,
        file_delete_failed_count=result.file_delete_failed_count,
        vector_collection_deleted=result.vector_collection_deleted,
        cleanup_errors=result.cleanup_errors,
    )


async def valid_local_file_source(
    source: ValidSourceDeps,
) -> Source:
    """验证数据源是否为本地文件类型，返回 source 实例或抛出 HTTPException"""
    if source.source_type != SourceType.LOCAL_FILE:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Source type does not support file upload",
        )
    return source


@router.post("/{source_uid}/items/upload", response_model=list[SourceItemRead])
async def upload_source_item(
    source: Annotated[Source, Depends(valid_local_file_source)],
    validated_files: Annotated[list[UploadFile], Depends(valid_files)],
    source_item_upload_service: SourceItemUploadServiceDeps,
):
    """
    文件上传接口；支持单文件和多文件

    Args:
        source: 验证存在的 source 实例
        validated_files: 已验证文件列表
        source_item_upload_service: 依赖注入的 SourceItemUploadService 实例

    Returns:
        上传成功的 SourceItemRead 列表
    """

    return await source_item_upload_service.upload_file(
        validated_files=validated_files,
        source=source,
    )


@router.get("/{source_uid}/items", response_model=list[SourceItemRead])
async def list_source_items(
    source: ValidSourceDeps,
    source_crud: SourceCRUDeps,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
):
    """获取 source 下的数据项列表"""
    items = await source_crud.list_source_items_by_source_id(
        source_id=source.id,
        limit=limit,
        offset=offset,
    )
    return [SourceItemRead.model_validate(item) for item in items]


@router.patch(
    "/{source_uid}/items/{source_item_uid}",
    response_model=SourceItemRead,
    responses=_conflict_response("Source item is being deleted"),
)
async def rename_source_item(
    source: ValidSourceDeps,
    source_item: Annotated[SourceItem, Depends(valid_source_item_from_path)],
    payload: Annotated[
        SourceItemRenameRequest,
        Body(..., description="SourceItem 展示名称更新数据"),
    ],
    source_item_service: SourceItemServiceDeps,
):
    """重命名 source item 展示字段，不修改 storage_key 或物理文件。"""
    try:
        renamed_item = await source_item_service.rename_source_item(
            source=source,
            source_item=source_item,
            title=payload.title,
        )
    except SourceItemDeleteConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return SourceItemRead.model_validate(renamed_item)


@router.get(
    "/{source_uid}/items/{source_item_uid}/download",
    response_class=FileResponse,
    responses={
        **_conflict_response("Source item is being deleted"),
        200: {
            "content": {"application/octet-stream": {}},
            "description": "Authenticated local source item download",
        },
    },
)
async def get_source_item_download(
    source: ValidSourceDeps,
    source_item: Annotated[SourceItem, Depends(valid_source_item_from_path)],
    source_item_service: SourceItemServiceDeps,
):
    """通过 Admin 鉴权直接下载 local file；web crawl 暂不支持下载。"""
    try:
        download_info = await source_item_service.get_download_info(
            source=source,
            source_item=source_item,
        )
    except SourceItemDeleteConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except SourceItemDownloadUnsupportedError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    if isinstance(download_info.target, Path):
        return FileResponse(
            path=download_info.target,
            filename=download_info.filename,
        )

    # NOTE: 保留逻辑，暂未实现；对象存储可在完成 Admin 鉴权后跳转到短时效预签名 URL
    return RedirectResponse(url=download_info.target, status_code=307)


@deletion_router.delete(
    "/{source_uid}/items/{source_item_uid}",
    response_model=SourceItemDeleteResponse,
    responses=_conflict_response("Source item deletion already in progress"),
)
async def delete_source_item(
    source_uid: Annotated[str, FastAPIPath(..., description="Source UID")],
    source_item_uid: Annotated[str, FastAPIPath(..., description="数据项 UID")],
    deletion: SourceItemDeletionServiceDeps,
):
    """删除 source item，并清理对应的向量与文件对象"""
    try:
        result = await deletion.delete_source_item(
            source_uid=source_uid,
            source_item_uid=source_item_uid,
        )
    except SourceItemMissingError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except SourceItemDeleteConflictError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc

    return SourceItemDeleteResponse(
        source_uid=source_uid,
        source_item_uid=source_item_uid,
        deleted_vector_count=result.deleted_vector_count,
        file_deleted=result.file_deleted,
    )


async def valid_web_crawl_source(
    source: ValidSourceDeps,
) -> Source:
    """验证数据源是否为 Web Crawl 类型，返回 source 实例或抛出 HTTPException"""
    if source.source_type != SourceType.WEB_CRAWL:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Source type does not support web crawl sync",
        )
    return source


async def get_web_crawl_config(
    source: Annotated[Source, Depends(valid_web_crawl_source)],
) -> WebCrawlConfig:
    """依赖注入接口：获取已验证的 WebCrawlConfig 实例"""
    # 获取对应配置
    if not source.web_crawl_config:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Web crawl config is empty for this source",
        )

    return WebCrawlConfig.model_validate(source.web_crawl_config)


@router.post(
    "/{source_uid}/crawl/sync",
    response_model=RAGJobStartResponse,
    status_code=status.HTTP_202_ACCEPTED,
    responses=_conflict_response(
        "同来源任务冲突", "source_crawl_active", "source_ingest_active"
    ),
)
async def sync_web_crawl(
    source: Annotated[Source, Depends(valid_web_crawl_source)],
    config: Annotated[WebCrawlConfig, Depends(get_web_crawl_config)],
    web_crawl_sync_service: WebCrawlSyncServiceDeps,
    rag_job_manager: RAGJobManagerDeps,
) -> RAGJobStartResponse:
    """
    创建 Web Crawl 同步任务
    """
    source_uid = source.uid
    # 在请求内复制属性，后台任务不再依赖请求 Session 中的 ORM 对象
    source_ref = SourceRef(
        id=source.id,
        uid=source.uid,
        collection_name=source.collection_name,
        source_type=source.source_type,
    )

    async def run_web_crawl(_):
        """web crawl sync service 封装函数；兼容 job manager 调用"""
        async for event in web_crawl_sync_service.sync_source(
            source_ref=source_ref,
            config=config,
        ):
            yield event

    job = await _start_job(
        rag_job_manager,
        job_type=RAGJobType.WEB_CRAWL_SYNC,
        source_uid=source_uid,
        active_group=_source_rag_active_group(source_uid),
        runner=run_web_crawl,
    )

    return RAGJobStartResponse.model_validate(job)


@router.post(
    "/{source_uid}/document/indexing",
    response_model=RAGJobStartResponse,
    status_code=status.HTTP_202_ACCEPTED,
    responses=_conflict_response("同来源任务冲突", "source_crawl_active"),
)
async def indexing_documents(
    source_uid: Annotated[str, Depends(valid_source_uid)],
    source_item_uids: Annotated[
        list[str],
        Depends(valid_source_item_uids),
    ],
    source_item_indexing_service: SourceItemIndexingServiceDeps,
    rag_job_manager: RAGJobManagerDeps,
) -> RAGJobStartResponse:
    """
    创建 index 任务
    """

    async def run_indexing(job):
        """文档 indexing service 封装函数；兼容 job manager 调用"""
        async for event in source_item_indexing_service.ingest_source_items(
            source_uid=source_uid,
            source_item_uids=source_item_uids,
            skip_uids=set(job.source_item_uids) - job.unfinished_item_uids,
        ):
            yield event

    job = await _start_job(
        rag_job_manager,
        job_type=RAGJobType.INDEXING,
        source_uid=source_uid,
        source_item_uids=source_item_uids,
        active_group=_source_rag_active_group(source_uid),
        runner=run_indexing,
    )

    return RAGJobStartResponse.model_validate(job)


@router.get(
    "/jobs/active",
    response_model=ActiveRAGJobsResponse,
)
async def list_active_rag_jobs(
    rag_job_manager: RAGJobManagerDeps,
) -> ActiveRAGJobsResponse:
    """获取所有正在运行的 RAG job。"""
    return ActiveRAGJobsResponse(
        jobs=[
            RAGJobRead.model_validate(job) for job in rag_job_manager.list_active_jobs()
        ]
    )


@router.get("/jobs/{job_uid}", response_model=RAGJobRead)
async def get_rag_job(
    job_uid: str,
    rag_job_manager: RAGJobManagerDeps,
) -> RAGJobRead:
    """获取指定 RAG job 状态。"""
    job = rag_job_manager.get_job(job_uid)
    if not job:
        raise HTTPException(status_code=404, detail="RAG job not found")

    return RAGJobRead.model_validate(job)


@router.post("/{source_uid}/document/pause", response_model=list[IngestPausedResponse])
async def pause_ingest(
    source: ValidSourceDeps,
    source_item_uids: Annotated[
        list[str],
        Body(
            ...,
            alias="itemUids",
            embed=True,
            description="数据项 UID 列表",
        ),
    ],
    source_item_indexing_service: SourceItemIndexingServiceDeps,
) -> list[IngestPausedResponse]:
    """
    暂停文档解析
    """
    if len(source_item_uids) > MAX_INGEST_SOURCE_ITEMS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Number of source items to ingest exceeds the maximum allowed count of {MAX_INGEST_SOURCE_ITEMS}",
        )

    source_item_uids = list(dict.fromkeys(source_item_uids))
    try:
        return await source_item_indexing_service.request_pause_ingest(
            source_uid=source.uid,
            source_item_uids=source_item_uids,
        )
    except IngestSourceMissing as exc:
        raise HTTPException(status_code=404, detail="Source not found") from exc


@router.post(
    "/{source_uid}/document/resume",
    response_model=RAGJobStartResponse,
    status_code=status.HTTP_202_ACCEPTED,
    responses=_conflict_response("同来源任务冲突", "source_crawl_active"),
)
async def resume_ingest(
    source_uid: Annotated[str, Depends(valid_source_uid)],
    source_items: Annotated[
        list[SourceItem],
        Depends(valid_source_items),
    ],
    source_item_indexing_service: SourceItemIndexingServiceDeps,
    rag_job_manager: RAGJobManagerDeps,
) -> RAGJobStartResponse:
    """
    创建恢复文档解析任务
    """

    not_paused_uids = [
        item.uid
        for item in source_items
        if item.status != SourceItemProcessStatus.PAUSED
    ]
    if not_paused_uids:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Source items are not paused: {not_paused_uids}",
        )

    source_item_uids = [item.uid for item in source_items]

    async def run_resume(job):
        """文档 resume service 封装函数；兼容 job manager 调用"""
        async for event in source_item_indexing_service.resume_source_items(
            source_uid=source_uid,
            source_item_uids=source_item_uids,
            skip_uids=set(job.source_item_uids) - job.unfinished_item_uids,
        ):
            yield event

    job = await _start_job(
        rag_job_manager,
        job_type=RAGJobType.RESUME_INGEST,
        source_uid=source_uid,
        source_item_uids=source_item_uids,
        active_group=_source_rag_active_group(source_uid),
        runner=run_resume,
    )

    return RAGJobStartResponse.model_validate(job)


# NOTE: 文档检索时，需要注意 status = "completed" 的数据项，才是可以被检索的；
