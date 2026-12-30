from app.core.constants import SourceItemProcessStatus


class RAGJobConflictError(Exception):
    """同来源存在互斥的抓取或索引任务"""


class IngestClaimConflictError(Exception):
    """条目状态或内容已变化，当前领取快照无法继续用于索引或发布"""

    def __init__(self, status: SourceItemProcessStatus) -> None:
        self.status = status
        super().__init__(status.value)


class IngestSourceMissing(LookupError):
    """来源在请求校验后被删除"""


class DocumentPausedException(Exception):
    """文档处理被用户请求暂停时抛出的异常，用于触发暂停事件"""

    pass


class SecretCryptoError(RuntimeError):
    """密钥加密相关错误的基类"""


class SecretKeyNotConfiguredError(SecretCryptoError):
    """密钥未配置错误，当尝试加密或解密时，如果没有正确配置加密密钥，则抛出此异常"""


class FileParserError(ValueError):
    """文件解析失败时抛出的业务异常"""


class SourceCreateError(Exception):
    """Source 创建异常基类"""

    pass


class SourceCreateValidationError(SourceCreateError):
    """Source 创建数据验证错误"""

    pass


class SourceCreateConflictError(SourceCreateError):
    """Source 创建冲突错误，例如同名数据源已存在"""

    pass


class SourceCreateStorageError(SourceCreateError):
    """Source 创建存储错误"""

    pass


class SourceUpdateValidationError(Exception):
    """Source 更新数据验证错误"""

    pass


class SourceUpdateConflictError(Exception):
    """Source 更新冲突错误，例如同名数据源已存在"""

    pass


class SourceDeleteStorageError(Exception):
    """Source 删除外部存储资源失败"""

    pass


class SourceItemMissingError(Exception):
    """条目不存在或不属于指定来源"""


class SourceItemDeletionError(RuntimeError):
    """条目清理失败或最终状态无法确认"""


class SourceItemDeleteConflictError(Exception):
    """SourceItem 当前状态不允许删除"""

    pass


class SourceItemDownloadUnsupportedError(Exception):
    """SourceItem 当前类型不支持下载"""

    pass


class GenerationScopeError(Exception):
    """Generation 不属于当前会话 scope"""

    pass


class RateLimitExceededError(Exception):
    """请求被限流时抛出的异常，用于触发限流事件"""

    def __init__(
        self,
        *,
        retry_after_seconds: int = 60,
        message: str = "Too many requests, please retry later.",
    ):
        self.retry_after_seconds = retry_after_seconds
        self.message = message


class VisitorRateLimitError(RateLimitExceededError):
    """Visitor 侧请求被限流时抛出的异常，用于触发限流事件"""

    code = "rate_limited"


class VisitorDailyLimitError(VisitorRateLimitError):
    code = "visitor_daily_limit"


class ChatPolicyError(Exception):
    """只允许将预定义的提示返回给客户端"""

    status_code = 503
    code = "policy_unavailable"
    detail = "Chat service is temporarily unavailable."


class VisitorPausedError(ChatPolicyError):
    code = "visitor_paused"
    detail = "Visitor chat is temporarily paused."
