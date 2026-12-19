from typing import Literal, Union

from pydantic import BaseModel, Field, ConfigDict
from pydantic.alias_generators import to_camel

from app.db.schemas import ChatMessageRead, ChatSessionRead, RAGSnapshot


class RAGRetrievalResult(BaseModel):
    """RAG 检索结果"""

    snapshot: RAGSnapshot
    context_content: str | None  # 基于检索结果构建的 RAG block，用于构建 context


# ========= Chat 流式对话 SSE 事件数据结构定义 =========
class SessionReadyData(BaseModel):
    event: Literal["session_ready"] = Field(default="session_ready")
    session: ChatSessionRead
    created: bool = False

    model_config = ConfigDict(
        alias_generator=to_camel,
        validate_by_alias=True,
        validate_by_name=True,
    )


class SessionTitleUpdatedData(BaseModel):
    event: Literal["session_title_updated"] = Field(default="session_title_updated")
    session: ChatSessionRead

    model_config = ConfigDict(
        alias_generator=to_camel,
        validate_by_alias=True,
        validate_by_name=True,
    )


class GenerationStartData(BaseModel):
    event: Literal["generation_start"] = Field(default="generation_start")
    generation_uid: str
    session_uid: str
    user_message: ChatMessageRead
    assistant_message: ChatMessageRead

    model_config = ConfigDict(
        alias_generator=to_camel,
        validate_by_alias=True,
        validate_by_name=True,
    )


class RAGReadyData(BaseModel):
    """RAG snapshot 已就绪；始终先于首个文本 delta 输出。"""

    event: Literal["rag_ready"] = Field(default="rag_ready")
    message_uid: str
    rag_snapshot: RAGSnapshot

    model_config = ConfigDict(
        alias_generator=to_camel,
        validate_by_alias=True,
        validate_by_name=True,
    )


class TextDeltaData(BaseModel):
    event: Literal["delta", "cancelled"]
    message_uid: str
    delta: str

    model_config = ConfigDict(
        alias_generator=to_camel,
        validate_by_alias=True,
        validate_by_name=True,
    )


class MessageDoneData(BaseModel):
    event: Literal["message_done"] = Field(default="message_done")
    message: ChatMessageRead

    model_config = ConfigDict(
        alias_generator=to_camel,
        validate_by_alias=True,
        validate_by_name=True,
    )


class ErrorData(BaseModel):
    event: Literal["error"] = Field(default="error")
    message: str
    error_id: str

    model_config = ConfigDict(
        alias_generator=to_camel,
        validate_by_alias=True,
        validate_by_name=True,
    )


ChatStreamEvent = Union[
    SessionReadyData,
    SessionTitleUpdatedData,
    GenerationStartData,
    RAGReadyData,
    TextDeltaData,
    MessageDoneData,
    ErrorData,
]
