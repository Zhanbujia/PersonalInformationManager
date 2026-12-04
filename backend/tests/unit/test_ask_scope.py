"""知识范围闭包的回归测试，不联网、不连接真实数据库。"""

import json
from contextlib import asynccontextmanager
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from app.agents.ask.context import AskContext
from app.agents.ask.tools import registry
from app.agents.ask.tools.scope import expand_scope
from app.errors import InvalidInput


class FakeDB:
    def __init__(self, rows=None):
        self.cursor = AsyncMock()
        self.cursor.fetchall.return_value = rows or []
        self.cursor.fetchone.return_value = None
        self.conn = AsyncMock()
        self.conn.execute.return_value = self.cursor

    @asynccontextmanager
    async def tx(self, user_id):
        yield self.conn


def tools(ctx, db):
    return {t.name: t for t in registry.build_tools(ctx, db)}


@pytest.mark.asyncio
@pytest.mark.parametrize('raw', ['bad', {}, ["bad"]])
async def test_scope_rejects_malformed(raw):
    with pytest.raises(InvalidInput):
        await expand_scope(AsyncMock(), raw)


@pytest.mark.asyncio
async def test_invalid_category_never_falls_back(monkeypatch):
    monkeypatch.setattr('app.repo.library.expand_collection_ids', AsyncMock(return_value=[]))
    with pytest.raises(InvalidInput):
        await expand_scope(AsyncMock(), [str(uuid4())])


@pytest.mark.asyncio
async def test_partial_invalid_scope_is_rejected(monkeypatch):
    valid, invalid = uuid4(), uuid4()
    monkeypatch.setattr('app.repo.library.expand_collection_ids', AsyncMock(return_value=[valid]))
    with pytest.raises(InvalidInput):
        await expand_scope(AsyncMock(), [str(valid), str(invalid)])


@pytest.mark.asyncio
async def test_explicit_scope_only_narrows(monkeypatch):
    root, child, outside = uuid4(), uuid4(), uuid4()
    ctx = AskContext(user_id=uuid4(), scope_collection_ids=[root, child])
    db = FakeDB()
    monkeypatch.setattr(registry, 'expand_scope', AsyncMock(return_value=[child, outside]))
    search = AsyncMock(return_value=([], 0))
    monkeypatch.setattr(registry.retrieval, 'hybrid_search', search)
    await tools(ctx, db)['search_records'].ainvoke({'query': '记录', 'collection_ids': [str(child)]})
    assert search.call_args.kwargs['collection_ids'] == [child]
    assert search.call_args.kwargs['kind'] is None  # 混合文字/文件语义不变。


@pytest.mark.asyncio
async def test_disjoint_scope_short_circuits(monkeypatch):
    ctx = AskContext(user_id=uuid4(), scope_collection_ids=[uuid4()])
    monkeypatch.setattr(registry, 'expand_scope', AsyncMock(return_value=[uuid4()]))
    search = AsyncMock()
    monkeypatch.setattr(registry.retrieval, 'hybrid_search', search)
    result = await tools(ctx, FakeDB())['search_records'].ainvoke(
        {'query': '记录', 'collection_ids': [str(uuid4())]}
    )
    assert json.loads(result)['count'] == 0
    search.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize('name,args', [
    ('search_by_time', {'start': '2026-01-01', 'end': '2026-12-31'}),
    ('find_library_files', {}),
    ('list_todos', {}),
])
async def test_queries_enforce_scope_in_sql(name, args):
    cid = uuid4()
    ctx = AskContext(user_id=uuid4(), scope_collection_ids=[cid])
    db = FakeDB()
    await tools(ctx, db)[name].ainvoke(args)
    sql, params = db.conn.execute.call_args.args
    assert 'collection_id = any(' in sql
    assert [str(cid)] in params.values()


@pytest.mark.asyncio
async def test_fulltext_denied_without_reading_or_registering(monkeypatch):
    ctx = AskContext(user_id=uuid4(), scope_collection_ids=[uuid4()])
    read = AsyncMock()
    monkeypatch.setattr(registry.records_repo, 'get_item', read)
    result = await tools(ctx, FakeDB())['get_record'].ainvoke({'item_id': str(uuid4())})
    assert 'error' in json.loads(result)
    read.assert_not_awaited()
    assert ctx.evidence == {}


@pytest.mark.asyncio
async def test_empty_scope_is_not_full_library(monkeypatch):
    ctx = AskContext(user_id=uuid4(), scope_collection_ids=[])
    search = AsyncMock()
    monkeypatch.setattr(registry.retrieval, 'hybrid_search', search)
    result = await tools(ctx, FakeDB())['search_records'].ainvoke({'query': '记录'})
    assert json.loads(result)['count'] == 0
    search.assert_not_awaited()


@pytest.mark.asyncio
async def test_generation_sources_are_scoped():
    ctx = AskContext(user_id=uuid4(), scope_collection_ids=[uuid4()])
    ctx.writer_llm = object()
    result = await tools(ctx, FakeDB())['generate_document'].ainvoke({'item_ids': [str(uuid4())]})
    assert 'error' in json.loads(result)
    assert not ctx.artifacts
