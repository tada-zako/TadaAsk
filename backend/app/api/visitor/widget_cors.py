import re
from collections.abc import Callable

from loguru import logger
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.datastructures import Headers, MutableHeaders
from starlette.exceptions import HTTPException
from starlette.responses import JSONResponse, PlainTextResponse, Response
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.crud import ProjectCRUD
from app.services.chat.generation_registry import GenerationRegistry, VisitorScope
from app.utils import normalize_origin


class WidgetScopedCORSMiddleware:
    """为访客提问、取消及预检统一校验来源，校验结果仅在本次请求内有效"""

    _path_pattern = re.compile(
        r"^/visitor/project/(?P<project_uid>[^/]+)/widget/(?P<widget_uid>[^/]+)/"
        r"(?:chat/stream|generation/(?P<generation_uid>[^/]+)/cancel)/?$"
    )

    def __init__(
        self,
        app: ASGIApp,
        *,
        session_factory: Callable[[], AsyncSession],
        generation_registry: Callable[[], GenerationRegistry],
    ) -> None:
        self.app = app
        self.session_factory = session_factory
        self.generation_registry = generation_registry

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        match = self._path_pattern.match(scope["path"])
        if not match:
            await self.app(scope, receive, send)
            return

        headers = Headers(scope=scope)
        method = scope["method"]
        origin = headers.get("origin")
        preflight = method == "OPTIONS" and "access-control-request-method" in headers
        if method != "POST" and not preflight:
            await self.app(scope, receive, send)
            return

        try:
            visitor = await self._resolve_scope(match, origin)
        except HTTPException as exc:
            if preflight:
                response = self._preflight_response(headers, allowed=False)
            else:
                response = JSONResponse(
                    {"detail": exc.detail},
                    status_code=exc.status_code,
                    headers={"Vary": "Origin"},
                )
            await response(scope, receive, send)
            return

        if preflight:
            response = self._preflight_response(headers, allowed=visitor is not None)
            await response(scope, receive, send)
            return

        scope.setdefault("state", {})["visitor_scope"] = visitor

        async def send_with_cors(message: Message) -> None:
            if message["type"] == "http.response.start":
                response_headers = MutableHeaders(scope=message)
                response_headers.add_vary_header("Origin")
                if visitor is not None and origin:
                    response_headers["Access-Control-Allow-Origin"] = origin
                    response_headers["Access-Control-Expose-Headers"] = (
                        "Retry-After, X-Request-ID"
                    )
            await send(message)

        await self.app(scope, receive, send_with_cors)

    async def _resolve_scope(
        self, match: re.Match[str], origin: str | None
    ) -> VisitorScope | None:
        """仅无法归属的取消请求返回空结果，允许接口按 IP 限流后幂等结束"""
        if not origin:
            raise HTTPException(403, "Origin header is required")
        try:
            normalized = normalize_origin(origin)
        except ValueError as exc:
            raise HTTPException(403, "Invalid Origin header") from exc

        project_uid, widget_uid, generation_uid = match.groups()
        if generation_uid is not None:
            generation = self.generation_registry().get(generation_uid)
            visitor = generation.visitor_scope if generation else None
            if (
                visitor is None
                or visitor.project_uid != project_uid
                or visitor.widget_uid != widget_uid
            ):
                return None
        else:
            async with self.session_factory() as session:
                widget = await ProjectCRUD(session).get_visitor_widget(
                    project_uid=project_uid, widget_uid=widget_uid
                )
            if widget is None:
                raise HTTPException(404, "Project widget not found")
            if not widget.is_enabled:
                raise HTTPException(403, "Project widget is disabled")

            visitor = VisitorScope(
                project_uid=project_uid,
                widget_uid=widget_uid,
                origin=widget.site_origin,
            )
            logger.bind(
                event="security.widget_origin.checked",
                project_uid=project_uid,
                widget_uid=widget_uid,
                origin_allowed=visitor.origin == normalized,
            ).debug("Widget origin checked")

        if visitor.origin != normalized:
            raise HTTPException(403, "Origin is not allowed for this widget")
        return visitor

    @staticmethod
    def _preflight_response(headers: Headers, *, allowed: bool) -> Response:
        response_headers = {
            "Access-Control-Allow-Methods": "POST, OPTIONS",
            "Access-Control-Max-Age": "600",
            "Vary": "Origin",
        }
        failures = []
        if headers["access-control-request-method"] != "POST":
            failures.append("method")
        if not allowed:
            failures.append("origin")
        if failures:
            return PlainTextResponse(
                "Disallowed CORS " + ", ".join(failures),
                status_code=400,
                headers=response_headers,
            )
        response_headers["Access-Control-Allow-Origin"] = headers["origin"]
        if requested := headers.get("access-control-request-headers"):
            response_headers["Access-Control-Allow-Headers"] = requested
        return Response(status_code=204, headers=response_headers)
