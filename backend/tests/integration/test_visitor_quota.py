import asyncio
from contextlib import asynccontextmanager
from datetime import UTC, date, datetime, timedelta

import httpx
import pytest
from openai import AsyncOpenAI
from alembic import command
from alembic.config import Config
from sqlalchemy import event, func, select

from app.api.visitor.endpoints.chat import get_visitor_completer
from app.core.config import DatabaseConfig
from app.core.constants import ChatMessageRole, ChatSessionType
from app.core.exceptions import VisitorDailyLimitError
from app.db import Database
from app.db.config import ALEMBIC_INI_PATH
from app.db.models import (
    ChatMessage,
    ChatSession,
    ModelProfile,
    Project,
    ProjectSettings,
    ProjectWidget,
    Provider,
    VisitorDailyRequest,
)
from app.services.chat.generation_registry import VisitorScope
from app.providers.adapters.openai_compatible.standard import (
    StandardOpenAICompatibleModel,
)
from app.services.visitor_quota import VisitorQuota
from tests.helpers import FakeCompleter, FakeStreamedResponse


pytestmark = pytest.mark.integration
ORIGIN = "https://example.test"
HEADERS = {"Origin": ORIGIN}
QUESTION = {"message": "hello"}
BEFORE_MIDNIGHT = datetime(2026, 12, 31, 15, 59, 59, 500000, tzinfo=UTC)


async def test_upgrade_concurrent_last_question_restart_and_midnight(tmp_path):
    config = DatabaseConfig(path=tmp_path / "visitor.sqlite3")
    database = Database(config)
    now = BEFORE_MIDNIGHT
    ip = "192.0.2.1"

    def upgrade_to_previous_head(connection):
        alembic = Config(str(ALEMBIC_INI_PATH))
        alembic.attributes.update(connection=connection, configure_logger=False)
        command.upgrade(alembic, "9c334119d1f9")

    try:
        async with database.engine.begin() as connection:
            await connection.run_sync(upgrade_to_previous_head)
        async with database.session_factory() as session, session.begin():
            project = Project(
                name="existing",
                project_settings=ProjectSettings(visitor_max_output_tokens=512),
            )
            chat = ChatSession(
                project=project,
                title="history",
                owner_type=ChatSessionType.VISITOR,
                provider="fake",
                model="fake",
            )
            chat.chat_messages.append(
                ChatMessage(
                    sequence=1,
                    role=ChatMessageRole.USER,
                    message="prior question",
                    provider="fake",
                    model="fake",
                )
            )
            session.add(chat)
        await database.migrate()
        async with database.session_factory() as session:
            assert (
                await session.scalar(select(ProjectSettings.visitor_max_output_tokens))
                == 512
            )
            assert await session.scalar(select(ChatSession.title)) == "history"
            assert await session.scalar(select(ChatMessage.message)) == "prior question"

        quota = VisitorQuota(database.session_factory, clock=lambda: now)
        await quota.accept(ip=ip, limit=2)
        results = await asyncio.gather(
            quota.accept(ip=ip, limit=2),
            quota.accept(ip=ip, limit=2),
            return_exceptions=True,
        )
        assert results.count(None) == 1
        assert sum(isinstance(r, VisitorDailyLimitError) for r in results) == 1
    finally:
        await database.close()

    database = Database(config)
    try:
        quota = VisitorQuota(database.session_factory, clock=lambda: now)
        with pytest.raises(VisitorDailyLimitError) as error:
            await quota.accept(ip=ip, limit=1)
        assert error.value.retry_after_seconds == 1
        async with database.session_factory() as session:
            assert await session.scalar(select(VisitorDailyRequest.accepted)) == 2

        now += timedelta(milliseconds=500)
        await quota.accept(ip=ip, limit=1)
        async with database.session_factory() as session:
            row = (await session.scalars(select(VisitorDailyRequest))).one()
            assert (row.day, row.ip, row.accepted) == (date(2027, 1, 1), ip, 1)
    finally:
        await database.close()


@pytest.fixture
async def visitor(app, db_session):
    provider = Provider(name="fake")
    profile = ModelProfile(provider=provider, model="fake-model")
    urls = []
    for name in ("first", "second"):
        widget = ProjectWidget(name=name, site_origin=ORIGIN)
        project = Project(
            name=name,
            widgets=[widget],
            project_settings=ProjectSettings(
                visitor_rag_enabled=False,
                visitor_default_provider=provider,
                visitor_default_model_profile=profile,
            ),
        )
        db_session.add(project)
        await db_session.flush()
        urls.append(f"/visitor/project/{project.uid}/widget/{widget.uid}")
    await db_session.commit()
    fake = FakeCompleter()
    app.dependency_overrides[get_visitor_completer] = lambda: fake
    app.state.settings.visitor_requests_per_ip_per_day = 1
    app.state.visitor_quota.clock = lambda: BEFORE_MIDNIGHT
    return fake, *urls


async def test_shared_ip_limit_and_rejection_release(app, client, db_session, visitor):
    fake, first, second = visitor
    app.state.settings.visitor_trust_proxy_headers = True
    headers = {**HEADERS, "X-Forwarded-For": "192.0.2.1, 10.0.0.1"}
    first_url = first + "/chat/stream"
    second_url = second + "/chat/stream"
    # 内存限流关闭时仍执行日限额
    allowed = await client.post(first_url, headers=headers, json=QUESTION)
    assert "event: message_done" in allowed.text
    denied = await client.post(second_url, headers=headers, json=QUESTION)
    assert denied.status_code == 429
    assert denied.json()["code"] == "visitor_daily_limit"
    assert denied.headers["Retry-After"] == "1"
    assert denied.headers["Access-Control-Allow-Origin"] == ORIGIN
    assert denied.headers["X-Request-ID"]
    assert "Retry-After" in denied.headers["Access-Control-Expose-Headers"]

    limiter = app.state.visitor_rate_limiter
    limiter.enabled = True
    mapped = {**HEADERS, "X-Forwarded-For": "::ffff:c000:201"}
    rejected = await client.post(first_url, headers=mapped, json=QUESTION)
    assert rejected.json()["code"] == "visitor_daily_limit"
    assert await db_session.scalar(select(func.count(ChatSession.id))) == 1
    assert len(fake.chat_calls) == len(fake.stream_calls) == 1
    assert not fake.structured_calls
    # 项目并发上限为 1，若上一次拒绝泄漏租约，换 IP 后仍会失败
    limiter.project_per_minute = 5
    other = {**HEADERS, "X-Forwarded-For": "2001:0db8:0:0::1"}
    accepted = await client.post(first_url, headers=other, json=QUESTION)
    assert "event: message_done" in accepted.text
    assert set(await db_session.scalars(select(VisitorDailyRequest.ip))) == {
        "192.0.2.1",
        "2001:db8::1",
    }


async def test_preflight_invalid_source_and_unavailable_quota(
    app, client, db_session, visitor, tmp_path
):
    fake, first, _ = visitor
    url = first + "/chat/stream"
    app.state.settings.visitor_trust_proxy_headers = True
    preflight = await client.options(
        url, headers={**HEADERS, "Access-Control-Request-Method": "POST"}
    )
    assert preflight.status_code == 204
    app.state.settings.visitor_chat_enabled = False
    invalid = await client.post(
        url, headers={"Origin": "https://other.test"}, json=QUESTION
    )
    assert invalid.status_code == 403 and "code" not in invalid.json()
    paused = await client.post(url, headers=HEADERS, json=QUESTION)
    assert paused.status_code == 503 and paused.json()["code"] == "visitor_paused"
    assert paused.headers["Access-Control-Allow-Origin"] == ORIGIN
    assert "Retry-After" not in paused.headers
    app.state.settings.visitor_chat_enabled = True
    for address in ("", "unknown", "fe80::1%eth0"):
        invalid = await client.post(
            url, headers={**HEADERS, "X-Forwarded-For": address}, json=QUESTION
        )
        assert (
            invalid.status_code == 503
            and invalid.json()["code"] == "policy_unavailable"
        )
    app.state.settings.visitor_trust_proxy_headers = False
    settings = await db_session.scalar(
        select(ProjectSettings).order_by(ProjectSettings.id)
    )
    settings.visitor_rag_enabled = True
    await db_session.commit()
    no_sources = await client.post(url, headers=HEADERS, json=QUESTION)
    assert (
        no_sources.status_code == 400
        and "No valid sources" in no_sources.json()["detail"]
    )
    settings.visitor_rag_enabled = False
    await db_session.commit()
    unmigrated = Database(DatabaseConfig(path=tmp_path / "unmigrated.sqlite3"))
    try:
        app.state.visitor_quota = VisitorQuota(unmigrated.session_factory)
        unavailable = await client.post(url, headers=HEADERS, json=QUESTION)
        assert unavailable.status_code == 503
        assert unavailable.json()["code"] == "policy_unavailable"
        assert "visitor_daily_requests" not in unavailable.text
    finally:
        await unmigrated.close()
    assert await db_session.scalar(select(func.count(VisitorDailyRequest.ip))) == 0
    assert await db_session.scalar(select(func.count(ChatSession.id))) == 0
    assert not fake.chat_calls and not fake.stream_calls and not fake.structured_calls


async def test_cancel_uses_only_registered_scope_without_sql(
    app, client, db_session, visitor
):
    _, first, second = visitor
    project_uid, widget_uid = first.split("/")[3::2]
    registry = app.state.generation_registry
    generation = registry.register(
        session_uid="visitor",
        visitor_scope=VisitorScope(project_uid, widget_uid, ORIGIN),
    )
    uid = generation.generation_uid
    path = f"/generation/{uid}/cancel"
    url = first + path
    preflight = {**HEADERS, "Access-Control-Request-Method": "POST"}
    widget = await db_session.scalar(
        select(ProjectWidget).where(ProjectWidget.uid == widget_uid)
    )
    widget.is_enabled = False
    widget.site_origin = "https://changed.test"
    await db_session.commit()

    statements = []
    engine = db_session.get_bind()

    def record_sql(conn, cursor, statement, parameters, context, executemany):
        statements.append(statement)

    event.listen(engine, "before_cursor_execute", record_sql)
    try:
        allowed = await client.options(url, headers=preflight)
        assert allowed.status_code == 204
        assert allowed.headers["Access-Control-Allow-Origin"] == ORIGIN
        denied = await client.options(
            url, headers={**preflight, "Origin": widget.site_origin}
        )
        assert denied.status_code == 400
        assert "Access-Control-Allow-Origin" not in denied.headers
        for headers in ({}, {"Origin": "null"}, {"Origin": widget.site_origin}):
            response = await client.post(url, headers=headers)
            assert response.status_code == 403
            assert "Access-Control-Allow-Origin" not in response.headers
        for other in (second, first.replace(widget_uid, "other")):
            response = await client.post(other + path, headers=HEADERS)
            assert response.json()["cancelled"] is False
            assert "Access-Control-Allow-Origin" not in response.headers
        assert not generation.cancel_event.is_set()

        origin = "https://EXAMPLE.test:443"
        cancelled = await client.post(url, headers={"Origin": origin})
        assert cancelled.json()["cancelled"] is True
        assert cancelled.headers["Access-Control-Allow-Origin"] == origin
        assert "Origin" in cancelled.headers["Vary"]
        assert generation.cancel_event.is_set()
        # 在仍有活跃快照时验证限流响应，避免与真实流的注销竞争
        app.state.visitor_rate_limiter.enabled = True
        repeated = await client.post(url, headers=HEADERS)
        assert repeated.json()["cancelled"] is False
        limited = await client.post(url, headers=HEADERS)
        assert limited.status_code == 429 and limited.json()["code"] == "rate_limited"
        assert limited.headers["Access-Control-Allow-Origin"] == ORIGIN
        assert int(limited.headers["Retry-After"]) > 0
        app.state.visitor_rate_limiter.enabled = False
        registry.unregister(uid)
        late = await client.post(url, headers=HEADERS)
        assert late.status_code == 200
        assert late.json()["cancelled"] is False
        assert "Access-Control-Allow-Origin" not in late.headers
        late_preflight = await client.options(url, headers=preflight)
        assert late_preflight.status_code == 400
        assert "Access-Control-Allow-Origin" not in late_preflight.headers

        admin = registry.register(session_uid="admin")
        protected = await client.post(
            first + f"/generation/{admin.generation_uid}/cancel", headers=HEADERS
        )
        assert protected.json()["cancelled"] is False
        assert not admin.cancel_event.is_set()
    finally:
        event.remove(engine, "before_cursor_execute", record_sql)
    assert statements == []


async def test_cancel_rechecks_generation_after_rate_limit(app, client, monkeypatch):
    registry = app.state.generation_registry
    generation = registry.register(
        session_uid="visitor", visitor_scope=VisitorScope("project", "widget", ORIGIN)
    )
    uid = generation.generation_uid

    async def finish_while_waiting(*, ip, project_uid, cancel):
        assert cancel and project_uid == "project"
        registry.unregister(uid)

    monkeypatch.setattr(
        app.state.visitor_rate_limiter, "check_request", finish_while_waiting
    )
    response = await client.post(
        f"/visitor/project/project/widget/widget/generation/{uid}/cancel",
        headers=HEADERS,
    )
    assert response.status_code == 200
    assert response.headers["Access-Control-Allow-Origin"] == ORIGIN
    assert response.json()["cancelled"] is False
    assert not generation.cancel_event.is_set()


@pytest.mark.parametrize("partial", ["", "already sent"])
async def test_cancel_while_paused_with_all_question_limits_reached(
    app, client, visitor, monkeypatch, db_session, partial
):
    fake, first, second = visitor
    registry = app.state.generation_registry
    app.state.visitor_rate_limiter.enabled = True
    app.state.visitor_rate_limiter.ip_per_minute = 2
    started = asyncio.Event()
    interrupted = asyncio.Event()
    closed = []

    async def delayed_chunks(self):
        if partial:
            self._text_buffer.append(partial)
            yield partial
        started.set()
        try:
            await asyncio.Event().wait()
        finally:
            interrupted.set()

    async def close_stream(self):
        closed.append(interrupted.is_set())

    monkeypatch.setattr(FakeStreamedResponse, "_get_stream_iter", delayed_chunks)
    monkeypatch.setattr(FakeStreamedResponse, "close_stream", close_stream)
    request = asyncio.create_task(
        client.post(first + "/chat/stream", headers=HEADERS, json=QUESTION)
    )
    try:
        await asyncio.wait_for(started.wait(), timeout=5)
        (uid,) = registry._registry
        path = f"/generation/{uid}/cancel"
        app.state.settings.visitor_chat_enabled = False
        preflight = await client.options(
            first + path, headers={**HEADERS, "Access-Control-Request-Method": "POST"}
        )
        assert preflight.status_code == 204
        denied = await client.post(
            first + path, headers={"Origin": "https://other.test"}
        )
        assert denied.status_code == 403
        assert "Access-Control-Allow-Origin" not in denied.headers
        other = await client.post(second + path, headers=HEADERS)
        assert other.json()["cancelled"] is False
        assert not registry.is_cancelled(uid)
        cancel = await client.post(first + path, headers=HEADERS)
        assert cancel.json()["cancelled"] is True
        assert cancel.headers["Access-Control-Allow-Origin"] == ORIGIN
        response = await asyncio.wait_for(request, timeout=2)
    finally:
        if not request.done():
            request.cancel()
            await asyncio.gather(request, return_exceptions=True)
    assert closed == [True]
    assert fake.last_stream.get().state == "interrupted"
    assert response.text.count("event: cancelled") == 1
    assert response.text.count("event: delta") == int(bool(partial))
    assert "event: error" not in response.text
    assert "event: message_done" not in response.text
    saved = await db_session.scalar(
        select(ChatMessage.message).where(ChatMessage.role == ChatMessageRole.ASSISTANT)
    )
    assert saved == partial
    assert registry.get(uid) is None
    assert not app.state.visitor_rate_limiter._active_ip
    assert not app.state.visitor_rate_limiter._active_project
    app.state.visitor_rate_limiter.enabled = False
    admin = registry.register(session_uid="admin")
    for target in (uid, admin.generation_uid):
        result = await client.post(
            second + f"/generation/{target}/cancel", headers=HEADERS
        )
        assert result.json()["cancelled"] is False
    assert not admin.cancel_event.is_set()


async def test_cancel_interrupts_provider_connection(app, client, visitor, monkeypatch):
    fake, first, _ = visitor
    opening = asyncio.Event()
    stopped = asyncio.Event()

    @asynccontextmanager
    async def blocked_connection(**kwargs):
        opening.set()
        try:
            await asyncio.Event().wait()
            yield
        finally:
            stopped.set()

    monkeypatch.setattr(fake, "stream_chat", blocked_connection)
    request = asyncio.create_task(
        client.post(first + "/chat/stream", headers=HEADERS, json=QUESTION)
    )
    try:
        await asyncio.wait_for(opening.wait(), timeout=5)
        (uid,) = app.state.generation_registry._registry
        cancel = await client.post(first + f"/generation/{uid}/cancel", headers=HEADERS)
        assert cancel.json()["cancelled"] is True
        response = await asyncio.wait_for(request, timeout=2)
        assert response.text.count("event: cancelled") == 1
        assert "event: message_done" not in response.text
        assert stopped.is_set()
        assert not app.state.generation_registry._registry
    finally:
        if not request.done():
            request.cancel()
            await asyncio.gather(request, return_exceptions=True)


@pytest.mark.parametrize("disconnect", [False, True])
async def test_blocked_sdk_stream_closes_on_cancel_or_disconnect(
    app, client, visitor, monkeypatch, disconnect
):
    fake, first, _ = visitor
    app.state.visitor_rate_limiter.enabled = True
    reading = asyncio.Event()
    disconnected = asyncio.Event()
    closed = []
    sent = []

    class BlockedStream(httpx.AsyncByteStream):
        async def __aiter__(self):
            reading.set()
            await asyncio.Event().wait()
            yield b""

        async def aclose(self):
            await asyncio.sleep(0)
            closed.append(True)

    def handler(request):
        return httpx.Response(
            200, headers={"content-type": "text/event-stream"}, stream=BlockedStream()
        )

    model = StandardOpenAICompatibleModel(
        model_perf="fake-model",
        provider_name="custom",
        api_key="test-key",
        base_url="https://mock.test/v1",
    )
    await model._client.close()
    model._client = AsyncOpenAI(
        api_key="test-key",
        base_url="https://mock.test/v1",
        http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler)),
    )
    monkeypatch.setattr(fake, "stream_chat", model.stream_chat)

    async def send(message):
        if message["type"] == "http.response.body":
            sent.append(message.get("body", b""))

    incoming = [{"type": "http.request", "body": b'{"message":"hello"}'}]

    async def receive():
        if incoming:
            return incoming.pop()
        await disconnected.wait()
        return {"type": "http.disconnect"}

    scope = {
        "type": "http",
        "method": "POST",
        "path": first + "/chat/stream",
        "query_string": b"",
        "client": ("192.0.2.1", 1234),
        "headers": [
            (b"origin", ORIGIN.encode()),
            (b"content-type", b"application/json"),
        ],
    }
    request = asyncio.create_task(app(scope, receive, send))
    try:
        await asyncio.wait_for(reading.wait(), timeout=5)
        (uid,) = app.state.generation_registry._registry
        if disconnect:
            disconnected.set()
        else:
            cancel = await client.post(
                first + f"/generation/{uid}/cancel", headers=HEADERS
            )
            assert cancel.json()["cancelled"] is True
        await asyncio.wait_for(request, timeout=2)
        assert closed == [True]
        assert not app.state.generation_registry._registry
        assert not app.state.visitor_rate_limiter._active_ip
        assert not app.state.visitor_rate_limiter._active_project
        body = b"".join(sent)
        assert body.count(b"event: cancelled") == int(not disconnect)
        assert b"event: message_done" not in body and b"event: error" not in body
    finally:
        if not request.done():
            request.cancel()
            await asyncio.gather(request, return_exceptions=True)
        await model._client.close()
