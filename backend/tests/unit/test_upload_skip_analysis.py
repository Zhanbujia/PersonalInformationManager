"""上传接口：只上传不解析（skipAnalysis）不投递任务、状态落到已跳过。"""
from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from app.api import items
from app.api.deps import current_user, get_db
from app.repo import infra as infra_repo
from app.repo import records as records_repo


class Conn:
    def __init__(self):
        self.calls = []

    async def execute(self, sql, params=None):
        self.calls.append((sql, params))
        return self

    async def fetchone(self):
        return None


class DB:
    def __init__(self):
        self.conn = Conn()

    @asynccontextmanager
    async def tx(self, _):
        yield self.conn


class FakeStore:
    def new_key(self, user_id, ext):
        return "k"

    async def save_upload(self, key, file, max_bytes):
        await file.read()
        return 1024, "digest"

    def remove(self, key):
        pass


@pytest.fixture
async def client(monkeypatch):
    app = FastAPI()
    app.include_router(items.router)
    auth = SimpleNamespace(id=uuid4())
    app.dependency_overrides[current_user] = lambda: auth
    db = DB()
    app.dependency_overrides[get_db] = lambda: db
    monkeypatch.setattr(items, "FileStore", FakeStore)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c, db, monkeypatch


async def test_skip_analysis_only_stores_file(client):
    c, db, mp = client
    created = {
        "id": uuid4(),
        "analysis_status": "pending",
        "captured_at": "2026-12-07T00:00:00Z",
    }
    mp.setattr(records_repo, "create_item", AsyncMock(return_value=(created, None)))
    enqueue = AsyncMock()
    mp.setattr(infra_repo, "enqueue", enqueue)

    res = await c.post(
        "/items/upload",
        files={"file": ("big.pdf", b"%PDF-1.4", "application/pdf")},
        data={"skipAnalysis": "true"},
    )
    assert res.status_code == 201
    assert res.json()["analysisStatus"] == "skipped"
    enqueue.assert_not_awaited()
    # 同一事务内把状态写成已跳过
    assert any("ingest_stage = 'skipped'" in sql for sql, _ in db.conn.calls)


async def test_default_upload_enqueues_ingest(client):
    c, db, mp = client
    created = {
        "id": uuid4(),
        "analysis_status": "pending",
        "captured_at": "2026-12-07T00:00:00Z",
    }
    mp.setattr(records_repo, "create_item", AsyncMock(return_value=(created, None)))
    enqueue = AsyncMock()
    mp.setattr(infra_repo, "enqueue", enqueue)

    res = await c.post("/items/upload", files={"file": ("a.pdf", b"%PDF-1.4", "application/pdf")})
    assert res.status_code == 201
    enqueue.assert_awaited_once()
