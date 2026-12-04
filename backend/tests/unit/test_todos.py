"""待办分页协议、稳定排序与幂等写入回归。"""
from contextlib import asynccontextmanager
from datetime import date
from unittest.mock import AsyncMock
from uuid import uuid4

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api import todos as api
from app.repo import todos


class Connection:
    def __init__(self, rows=None, row=None):
        self.rows = rows or []
        self.row = row
        self.calls = []

    async def execute(self, sql, params=None):
        self.calls.append((sql, params))
        return self

    async def fetchall(self):
        return self.rows

    async def fetchone(self):
        return self.row


class DB:
    @asynccontextmanager
    async def tx(self, user_id):
        yield object()


async def test_list_pagination_stable_and_filter_count_matches():
    conn = Connection(row={"total": 701})
    due = date(2026, 12, 4)
    await todos.list_todos(conn, status="open", due_before=due, limit=50, offset=500)
    sql, params = conn.calls[-1]
    assert "created_at desc, id asc" in sql
    assert "offset %(offset)s" in sql
    assert params == {"limit": 50, "offset": 500, "status": "open", "due_before": due}
    assert await todos.count_todos(conn, status="open", due_before=due) == 701
    assert conn.calls[-1][1] == {"status": "open", "due_before": due}
    assert "user_id = current_user_id()" in conn.calls[-1][0]


async def test_grouped_has_real_pagination_not_500_cap():
    conn = Connection()
    await todos.group_for_review(conn, limit=50, offset=650)
    sql, params = conn.calls[-1]
    assert "limit 500" not in sql
    assert "created_at desc, id asc" in sql
    assert "offset %(offset)s" in sql
    assert params == {"limit": 50, "offset": 650}
    assert "status = 'open'" in sql


async def test_api_reports_total_and_has_more_including_empty_last_page(monkeypatch):
    monkeypatch.setattr(todos, "count_todos", AsyncMock(return_value=701))
    read = AsyncMock(return_value=[{"id": "one"}])
    monkeypatch.setattr(todos, "list_todos", read)
    auth = type("Auth", (), {"id": uuid4()})()
    result = await api.list_todos(auth=auth, db=DB(), status="open", due_before=None, limit=50, offset=500)
    assert result == {"items": [{"id": "one"}], "total": 701, "hasMore": True}
    assert read.call_args.kwargs["offset"] == 500
    read.return_value = []
    result = await api.list_todos(auth=auth, db=DB(), status="open", due_before=None, limit=50, offset=750)
    assert result == {"items": [], "total": 701, "hasMore": False}


async def test_grouped_metadata_and_empty_buckets(monkeypatch):
    monkeypatch.setattr(todos, "count_todos", AsyncMock(return_value=701))
    read = AsyncMock(return_value=[])
    monkeypatch.setattr(todos, "group_for_review", read)
    result = await api.grouped(auth=type("Auth", (), {"id": uuid4()})(), db=DB(), limit=50, offset=750)
    assert result["total"] == 701
    assert result["hasMore"] is False
    assert [g["bucket"] for g in result["groups"]] == ["today", "week", "later", "someday"]
    assert all(not g["todos"] for g in result["groups"])
    assert read.call_args.kwargs == {"limit": 50, "offset": 750}


def test_http_pagination_validation_and_serialization(monkeypatch):
    monkeypatch.setattr(todos, "count_todos", AsyncMock(return_value=701))
    monkeypatch.setattr(todos, "list_todos", AsyncMock(return_value=[]))
    monkeypatch.setattr(todos, "group_for_review", AsyncMock(return_value=[]))
    app = FastAPI()
    app.include_router(api.router)
    app.dependency_overrides[api.current_user] = lambda: type("Auth", (), {"id": uuid4()})()
    app.dependency_overrides[api.get_db] = lambda: DB()
    with TestClient(app) as client:
        for endpoint in ("/todos", "/todos/grouped"):
            result = client.get(endpoint + "?offset=750&limit=50")
            assert result.status_code == 200
            assert result.json()["total"] == 701
            assert result.json()["hasMore"] is False
            for query in ("limit=0", "limit=201", "offset=-1"):
                assert client.get(endpoint + "?" + query).status_code == 422


async def test_same_client_id_returns_existing_row():
    conn = Connection()
    conn.fetchone = AsyncMock(side_effect=[None, {"id": "existing"}])
    user_id = uuid4()
    result = await todos.create_todo(conn, user_id=user_id, text="待办", due_date=None,
                                     priority=2, source_item_id=None, source_quote=None,
                                     client_id="web-retry")
    assert result == {"id": "existing"}
    assert "on conflict (user_id, client_id) do nothing" in conn.calls[0][0]
    assert conn.calls[1][1] == (str(user_id), "web-retry")


async def test_patch_can_clear_due_date_but_not_when_omitted():
    """不传 dueDate 表示不动；显式 null 才是清除。"""
    from app.repo import todos as repo

    class C:
        def __init__(self):
            self.calls = []

        async def execute(self, sql, params=None):
            self.calls.append((sql, params))
            return self

        async def fetchone(self):
            return {"id": "x"}

    omitted = C()
    await repo.patch_todo(omitted, uuid4(), text="改字")
    assert "due_date =" not in omitted.calls[-1][0]

    cleared = C()
    await repo.patch_todo(cleared, uuid4(), clear_due=True)
    assert "due_date = null" in cleared.calls[-1][0]
