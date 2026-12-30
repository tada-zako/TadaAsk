import asyncio
from dataclasses import dataclass
import uuid

from app.utils import TTLCache


class GenerationStopped(Exception):
    """用户主动停止生成，区别于连接断开导致的任务取消"""


@dataclass(frozen=True)
class VisitorScope:
    project_uid: str
    widget_uid: str
    origin: str


@dataclass
class ActiveGeneration:
    """LLM 生成对象；用于管理 LLM 输出的连接"""

    generation_uid: str
    session_uid: str
    message_uid: str | None
    cancel_event: asyncio.Event
    visitor_scope: VisitorScope | None

    def check_cancelled(self) -> None:
        if self.cancel_event.is_set():
            raise GenerationStopped


class GenerationRegistry:
    """LLM 生成对象注册器；用于跟踪和管理活跃的 LLM 生成对象"""

    def __init__(self):
        self._registry: dict[str, ActiveGeneration] = {}
        # 让刚结束的任务仍可跨域读取幂等响应，不保留生成 ID、会话或取消事件
        self._recent_widgets = TTLCache[tuple[str, str], VisitorScope](ttl_seconds=60)

    def register(
        self,
        *,
        session_uid: str,
        message_uid: str | None = None,
        visitor_scope: VisitorScope | None = None,
    ) -> ActiveGeneration:
        """注册新的 LLM 生成对象"""
        generation = ActiveGeneration(
            generation_uid=str(uuid.uuid4()),
            session_uid=session_uid,
            message_uid=message_uid,
            cancel_event=asyncio.Event(),
            visitor_scope=visitor_scope,
        )

        self._registry[generation.generation_uid] = generation
        return generation

    def cancel_scope(
        self, generation_uid: str, project_uid: str, widget_uid: str
    ) -> VisitorScope | None:
        """优先使用目标任务开流时的来源，近期记录仅用于返回无操作响应"""
        generation = self._registry.get(generation_uid)
        scope = generation.visitor_scope if generation else None
        if (
            scope
            and scope.project_uid == project_uid
            and scope.widget_uid == widget_uid
        ):
            return scope
        return self._recent_widgets.get((project_uid, widget_uid))

    def cancel_visitor(self, generation_uid: str, scope: VisitorScope) -> bool:
        generation = self._registry.get(generation_uid)
        if (
            generation is None
            or generation.visitor_scope != scope
            or generation.cancel_event.is_set()
        ):
            return False
        return self.cancel(generation_uid)

    def cancel(self, generation_uid: str) -> bool:
        """设置取消事件；用于通知 LLM 异步生成器取消生成"""
        generation = self._registry.get(generation_uid)
        if not generation:
            return False

        generation.cancel_event.set()
        return True

    def get(self, generation_uid: str) -> ActiveGeneration | None:
        """获取活跃 generation；不存在则返回 None"""
        return self._registry.get(generation_uid)

    def is_cancelled(self, generation_uid: str) -> bool:
        """检查 cancel 信号是否被设置"""
        generation = self._registry.get(generation_uid)
        return bool(generation and generation.cancel_event.is_set())

    def unregister(self, generation_uid: str) -> None:
        """移除 LLM 生成对象"""
        generation = self._registry.pop(generation_uid, None)
        if generation and (scope := generation.visitor_scope):
            self._recent_widgets.set((scope.project_uid, scope.widget_uid), scope)
