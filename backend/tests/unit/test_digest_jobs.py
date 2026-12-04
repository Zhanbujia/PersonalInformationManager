"""回顾任务归属、失败状态、幂等与兼容分页。"""
from contextlib import asynccontextmanager
from datetime import date
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from app.api import digests
from app.api.deps import current_user, get_db, get_worker_db
from app.errors import InvalidInput
from app.repo import digests as repo


class DB:
    @asynccontextmanager
    async def system_tx(self):
        yield None

    @asynccontextmanager
    async def tx(self, _):
        yield None


@pytest.fixture
async def client(monkeypatch):
    app = FastAPI()
    app.include_router(digests.router)
    from types import SimpleNamespace
    auth = SimpleNamespace(id=uuid4())
    app.dependency_overrides[current_user] = lambda: auth
    app.dependency_overrides[get_db] = DB
    app.dependency_overrides[get_worker_db] = DB
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c, auth


@pytest.mark.parametrize("finished,result,status", [
    (None, None, "running"), (True, None, "failed"),
    (True, {"digestId": "digest"}, "done"),
])
async def test_status(client, monkeypatch, finished, result, status):
    c, auth = client
    progress = AsyncMock(return_value={"id": 8, "kind": "digest", "attempts": 3,
        "max_attempts": 3, "finished_at": finished, "result": result, "last_error": "error"})
    monkeypatch.setattr(repo, "job_progress", progress)
    response = await c.get("/digests/jobs/8")
    assert response.status_code == 200
    assert response.json()["status"] == status
    progress.assert_awaited_once_with(None, 8, auth.id)


async def test_job_query_scoped_to_payload_owner_and_kind():
    conn = AsyncMock()
    conn.execute.return_value.fetchone.return_value = None
    user = uuid4()
    assert await repo.job_progress(conn, 7, user) is None
    sql, params = conn.execute.call_args.args
    assert "kind = 'digest'" in sql and "payload->>'userId' = %s" in sql
    assert params == (7, str(user))


async def test_request_idempotency_and_conflict():
    conn = AsyncMock()
    user = uuid4()
    payload = {"userId": str(user), "kind": "weekly", "periodStart": "2026-11-01",
               "periodEnd": "2026-11-07"}
    conn.execute.return_value.fetchone.return_value = {"id": 42, "payload": payload}
    args = {"user_id": user, "kind": "weekly", "start": date(2026, 11, 1),
            "end": date(2026, 11, 7), "request_key": "same-request"}
    assert await repo.enqueue_digest(conn, **args) == 42
    assert not any("insert" in call.args[0] for call in conn.execute.call_args_list)
    with pytest.raises(InvalidInput):
        await repo.enqueue_digest(conn, **{**args, "kind": "monthly"})


async def test_legacy_and_paginated_history(client, monkeypatch):
    c, _ = client
    listing = AsyncMock(return_value=[{"id": str(i)} for i in range(3)])
    monkeypatch.setattr(repo, "list_digests", listing)
    monkeypatch.setattr(repo, "get_digest", AsyncMock(side_effect=lambda _, id: {"id": id}))
    # 列表现在会补「采纳状态 + 证据标题」，这里只关心分页包装，直接返回空。
    monkeypatch.setattr(repo, "action_states", AsyncMock(return_value={}))
    monkeypatch.setattr(repo, "digest_evidence", AsyncMock(return_value={}))
    monkeypatch.setattr(
        digests, "_to_out", lambda row, states=None, evidence=None: row
    )
    page = await c.get("/digests?paginated=true&limit=2&offset=4")
    assert page.json() == {"items": [{"id": "0"}, {"id": "1"}], "hasMore": True,
                           "offset": 4, "limit": 2}
    listing.assert_awaited_with(None, limit=3, offset=4)
    # 同一入口默认仍返回数组，不要求旧客户端识别分页包装。
    legacy = await digests.list_digests(auth=client[1], db=DB(), limit=2, offset=0,
                                        paginated=False)
    assert legacy == [{"id": "0"}, {"id": "1"}]


async def test_generation_reuses_committed_output(monkeypatch):
    from app.agents.digest.generate import DigestContext, generate_digest
    digest_id = uuid4()
    lookup = AsyncMock(return_value=digest_id)
    monkeypatch.setattr(repo, "digest_for_job", lookup)
    stats = AsyncMock()
    monkeypatch.setattr(repo, "collect_stats", stats)
    result = await generate_digest(DigestContext(DB(), None), user_id=uuid4(), kind="weekly",
                                  period_start=date.today(), period_end=date.today(), source_job_id=9)
    assert result == digest_id
    stats.assert_not_awaited()
