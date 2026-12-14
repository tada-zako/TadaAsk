import re
from typing import TypeVar

from pydantic import BaseModel, ValidationError


T = TypeVar("T", bound=BaseModel)


def parse_structured_output(text: str, schema: type[T]) -> T:
    """解析结构化输出"""
    try:
        return schema.model_validate_json(text)
    except ValidationError as exc:
        # 清理包装无法修正字段含义或类型
        if any(error["type"] != "json_invalid" for error in exc.errors()):
            raise

        cleaned = text.strip().removeprefix("\ufeff").strip()
        # 只接受完整包裹响应的单层围栏
        fenced = re.fullmatch(
            r"```(?:json)?[ \t]*\r?\n(.*?)\r?\n```",
            cleaned,
            flags=re.DOTALL | re.IGNORECASE,
        )
        if fenced:
            cleaned = fenced.group(1).strip()
        if cleaned == text:
            raise

        return schema.model_validate_json(cleaned)
