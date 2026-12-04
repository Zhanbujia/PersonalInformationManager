"""回顾建议采纳：状态序列化、幂等关联与边界校验。"""
from contextlib import asynccontextmanager
from datetime import date, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.responses import JSONResponse
from httpx import ASGITransport, AsyncClient

from app.api import digests
from app.api.deps import current_user, get_db
from app.errors import AppError, InvalidInput, NotFound
from app.repo import digests as repo


class Conn:
    def __init__(self, row=None):
        self.row = row

    async def execute(self, sql, params=None):
        return self

    async def fetchone(self):
        return self.row


class DB:
    @asynccontextmanager
    async def tx(self, _):
        yield Conn()


@pytest.fixture
async def client(monkeypatch):
    app = FastAPI()
    app.include_router(digests.router)

    @app.exception_handler(AppError)
    async def _handle(_request, exc: AppError):
        return JSONResponse(status_code=exc.status_code, content=exc.to_payload())

    auth = SimpleNamespace(id=uuid4())
    app.dependency_overrides[current_user] = lambda: auth
    app.dependency_overrides[get_db] = DB
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c, auth, monkeypatch


async def test_digest_detail_exposes_action_states_and_evidence(client):
    c, _, mp = client
    digest_id = uuid4()
    row = {
        "id": digest_id,
        "kind": "weekly",
        "period_start": date(2026, 11, 23),
        "period_end": date(2026, 11, 29),
        "content_md": "本周",
        "stats": {},
        "action_items": [{"text": "跟进 A", "reason": "因为 B", "evidenceItemIds": []}],
        "adopted_actions": [],
        "stale": False,
        "model": "m",
        "created_at": datetime(2026, 12, 1),
    }
    mp.setattr(repo, "get_digest", AsyncMock(return_value=row))
    mp.setattr(
        repo,
        "action_states",
        AsyncMock(return_value={str(digest_id): [
            {"index": 0, "todoId": str(uuid4()), "todoStatus": "open"}
        ]}),
    )
    mp.setattr(
        repo,
        "digest_evidence",
        AsyncMock(return_value={str(digest_id): [
            {"itemId": str(uuid4()), "title": "来源记录", "kind": "note"}
        ]}),
    )
    res = await c.get(f"/digests/{digest_id}")
    assert res.status_code == 200
    body = res.json()
    # 出参统一 camelCase，前端据此显示「已加入待办」和依据
    assert body["adoptedActions"][0]["todoStatus"] == "open"
    assert body["evidence"][0]["title"] == "来源记录"


async def test_adopt_requires_existing_todo_and_valid_index(client):
    c, auth, mp = client
    digest_id = uuid4()
    todo_id = uuid4()

    class TodoDB(DB):
        @asynccontextmanager
        async def tx(self, _):
            yield Conn(row={"id": todo_id, "status": "open"})

    c._transport.app.dependency_overrides[get_db] = TodoDB  # type: ignore[attr-defined]
    mp.setattr(
        repo,
        "adopt_action",
        AsyncMock(return_value={"index": 0, "todoId": str(todo_id), "adoptedAt": "t"}),
    )
    ok = await c.post(f"/digests/{digest_id}/actions/0/adopt", json={"todoId": str(todo_id)})
    assert ok.status_code == 200
    assert ok.json()["todoStatus"] == "open"

    # 序号越界：仓储返回 None，接口应报 400 而不是写入一条空关联
    mp.setattr(repo, "adopt_action", AsyncMock(return_value=None))
    bad = await c.post(f"/digests/{digest_id}/actions/9/adopt", json={"todoId": str(todo_id)})
    assert bad.status_code == 400

    # 待办不属于当前租户：RLS 查不到，直接 404
    class EmptyDB(DB):
        @asynccontextmanager
        async def tx(self, _):
            yield Conn(row=None)

    c._transport.app.dependency_overrides[get_db] = EmptyDB  # type: ignore[attr-defined]
    missing = await c.post(f"/digests/{digest_id}/actions/0/adopt", json={"todoId": str(todo_id)})
    assert missing.status_code == 404
    _ = (InvalidInput, NotFound, auth)
