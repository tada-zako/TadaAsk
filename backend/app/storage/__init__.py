from pathlib import Path

from .base import FileDownloadTarget, FileStorage

__all__ = [
    "FileDownloadTarget",
    "FileStorage",
]


def file_storage_factory(
    storage_backend: str,
    *,
    base_path: Path,
) -> FileStorage:
    """文件存储工厂函数；根据配置返回对应的文件存储实例"""
    if storage_backend == "local":
        from .base import LocalFileStorage

        return LocalFileStorage(base_path=base_path)
    raise ValueError(f"Unsupported file storage provider: {storage_backend}")
