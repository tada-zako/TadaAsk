import asyncio
from collections.abc import Coroutine
from typing import Any

from loguru import logger


async def wait_for_storage[T](operation: Coroutine[Any, Any, T]) -> T:
    """外层取消时仍等待已启动的存储操作退出，避免清理或关闭资源时仍有读写"""
    task = asyncio.create_task(operation)
    try:
        return await asyncio.shield(task)
    except asyncio.CancelledError:
        while not task.done():
            try:
                await asyncio.shield(task)
            except asyncio.CancelledError:
                continue
            except Exception:
                break
        if not task.cancelled() and (error := task.exception()) is not None:
            logger.opt(exception=error).error(
                "Storage operation failed during cancellation"
            )
        raise
