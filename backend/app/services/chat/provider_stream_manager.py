import asyncio
from collections.abc import AsyncIterator, Awaitable
from contextlib import AbstractAsyncContextManager, AsyncExitStack
from typing import Self

from anyio import CancelScope
from loguru import logger

from app.providers import StreamedResponse
from .generation_registry import ActiveGeneration, GenerationStopped


class ProviderStreamManager:
    """管理一次回答的上游连接、可中断读取和资源回收"""

    def __init__(self, generation: ActiveGeneration):
        self._generation = generation
        self._stack = AsyncExitStack()

    async def __aenter__(self) -> Self:
        await self._stack.__aenter__()
        self._stopped = asyncio.create_task(self._generation.cancel_event.wait())
        return self

    async def open(
        self, upstream: AbstractAsyncContextManager[StreamedResponse]
    ) -> StreamedResponse:
        """可中断地建立连接，返回 Provider 的原始响应流"""
        self._generation.check_cancelled()
        # 建连任务先登记退出回调，避免建连成功与取消同时发生时遗漏关流
        return await self._wait_for(self._stack.enter_async_context(upstream))

    async def iter_text(self, response: StreamedResponse) -> AsyncIterator[str]:
        """读取前检查停止信号，读取后丢弃与取消同时到达的文本"""
        chunks = aiter(response)
        while True:
            self._generation.check_cancelled()
            chunk = await self._wait_for(anext(chunks, None))
            self._generation.check_cancelled()
            if chunk is None:
                return
            yield chunk

    async def _wait_for[T](self, operation: Awaitable[T]) -> T:
        pending = asyncio.ensure_future(operation)
        try:
            await asyncio.wait(
                (pending, self._stopped), return_when=asyncio.FIRST_COMPLETED
            )
            if self._stopped.done():
                raise GenerationStopped
        except BaseException:
            # FastAPI 断连会在每个等待点再次取消，必须让 SDK 完成读取任务的 finally
            with CancelScope(shield=True):
                pending.cancel()
                await asyncio.gather(pending, return_exceptions=True)
            raise
        return pending.result()

    async def __aexit__(self, exc_type, exc, traceback):
        with CancelScope(shield=True):
            self._stopped.cancel()
            try:
                return await self._stack.__aexit__(exc_type, exc, traceback)
            except Exception as close_error:
                if not isinstance(
                    exc, (GenerationStopped, asyncio.CancelledError, GeneratorExit)
                ):
                    raise
                # 清理异常不能覆盖原本的取消或断连，更不能向已断开的客户端写错误事件
                logger.bind(error_type=type(close_error).__name__).warning(
                    "Failed to close cancelled provider stream"
                )
                return False
            finally:
                await asyncio.gather(self._stopped, return_exceptions=True)
