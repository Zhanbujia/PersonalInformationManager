"""导入面板全量汇总、状态筛选与分页兼容。"""
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from app.api import library
from app.api.deps import current_user, get_db
from app.repo import library as repo


class DB:
    @asynccontextmanager
    async def tx(self, _):
        yield None


async def test_global_summary_and_filtered_page(monkeypatch):
    now = datetime.now(UTC)
    row = dict(id=uuid4(), captured_at=now, ingest_stage='failed', analysis_status='failed')
    listing = AsyncMock(return_value=[row])
    monkeypatch.setattr(repo, 'list_import_rows', listing)
    monkeypatch.setattr(repo, 'queued_positions', AsyncMock(return_value={}))
    monkeypatch.setattr(repo, 'recent_ingest_history', AsyncMock(return_value=[]))
    monkeypatch.setattr(repo, 'import_totals', AsyncMock(return_value={
        'queued': 1, 'running': 0, 'done': 98, 'failed': 1, 'skipped': 0,
        'total': 100, 'progress_sum': 9800,
        'oldest_queued_at': now - timedelta(seconds=120),
    }))
    app = FastAPI()
    app.include_router(library.router)
    app.dependency_overrides[current_user] = lambda: SimpleNamespace(id=uuid4())
    app.dependency_overrides[get_db] = DB
    async with AsyncClient(transport=ASGITransport(app=app), base_url='http://test') as c:
        result = (await c.get('/library/imports?status=failed&limit=10&offset=20')).json()
        assert result['total'] == 1
        assert result['summary']['total'] == 100
        assert result['summary']['progress'] == 98
        assert result['summary']['workerStalled'] is True
        assert len(result['items']) == 1
        listing.assert_awaited_with(None, limit=10, offset=20, status='failed')
        legacy = (await c.get('/library/imports?limit=60')).json()
        assert legacy['total'] == 100
        assert 'items' in legacy and 'summary' in legacy
        assert (await c.get('/library/imports?status=invalid')).status_code == 422
        assert (await c.get('/library/imports?offset=-1')).status_code == 422


async def test_repo_status_filter_parameterization_and_active_order():
    conn = AsyncMock()
    conn.execute.return_value.fetchall.return_value = []
    await repo.list_import_rows(conn, 10, offset=20, status='failed')
    sql, params = conn.execute.call_args.args
    assert params == {'limit': 10, 'offset': 20, 'status': 'failed'}
    assert 'offset %(offset)s' in sql
    assert 'then 0' in sql and 'then 1' in sql
    assert "analysis_status in ('done', 'failed', 'skipped')" in sql
    await repo.list_import_rows(conn, status='active')
    assert "in ('queued', 'running')" in conn.execute.call_args.args[0]
    await repo.queued_positions(conn)
    assert repo.IMPORT_STATUS in conn.execute.call_args.args[0]


async def test_repo_aggregate_has_no_recent_limit():
    conn = AsyncMock()
    conn.execute.return_value.fetchall.return_value = [
        {'status': 'done', 'n': 100, 'progress_sum': 10000, 'oldest_queued_at': None},
        {'status': 'queued', 'n': 2, 'progress_sum': 0, 'oldest_queued_at': None},
    ]
    totals = await repo.import_totals(conn)
    assert totals['total'] == 102 and totals['queued'] == 2
    assert 'limit' not in conn.execute.call_args.args[0].lower()
