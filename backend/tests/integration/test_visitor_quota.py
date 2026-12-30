import asyncio
from datetime import UTC, date, datetime, timedelta

import pytest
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
        repeated = await client.post(url, headers=HEADERS)
        assert repeated.json()["cancelled"] is False
        registry.unregister(uid)
        late = await client.post(url, headers=HEADERS)
        assert late.json()["cancelled"] is False
        assert late.headers["Access-Control-Allow-Origin"] == ORIGIN

        admin = registry.register(session_uid="admin")
        protected = await client.post(
            first + f"/generation/{admin.generation_uid}/cancel", headers=HEADERS
        )
        assert protected.json()["cancelled"] is False
        assert not admin.cancel_event.is_set()
    finally:
        event.remove(engine, "before_cursor_execute", record_sql)
    assert statements == []


async def test_cancel_while_paused_with_all_question_limits_reached(
    app, client, visitor, monkeypatch
):
    _, first, second = visitor
    registry = app.state.generation_registry
    app.state.visitor_rate_limiter.enabled = True
    app.state.visitor_rate_limiter.ip_per_minute = 2
    started = asyncio.Event()
    resume = asyncio.Event()

    async def delayed_chunks(self):
        started.set()
        await resume.wait()
        yield "answer"

    monkeypatch.setattr(FakeStreamedResponse, "_get_stream_iter", delayed_chunks)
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
        limited = await client.post(first + path, headers=HEADERS)
        assert limited.status_code == 429 and limited.json()["code"] == "rate_limited"
        assert limited.headers["Access-Control-Allow-Origin"] == ORIGIN
        assert int(limited.headers["Retry-After"]) > 0
    finally:
        resume.set()
        response = await request
    assert "event: cancelled" in response.text
    assert "event: message_done" not in response.text
    assert registry.get(uid) is None
    app.state.visitor_rate_limiter.enabled = False
    admin = registry.register(session_uid="admin")
    for target in (uid, admin.generation_uid):
        result = await client.post(
            second + f"/generation/{target}/cancel", headers=HEADERS
        )
        assert result.json()["cancelled"] is False
    assert not admin.cancel_event.is_set()
