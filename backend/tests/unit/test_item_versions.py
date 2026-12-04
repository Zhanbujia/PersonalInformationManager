"""记录内容版本与分析版本隔离、事务内条件更新。"""
from contextlib import asynccontextmanager
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from app.api import items
from app.repo import records
from app.schemas.models import ItemPatchIn


class Connection:
    def __init__(self, row=None):
        self.row = row
        self.calls = []

    async def execute(self, sql, params=None):
        self.calls.append((sql, params))
        return self

    async def fetchone(self):
        return self.row


async def test_repo_update_compares_and_increments_version_atomically():
    conn = Connection()
    await records.patch_item(conn, uuid4(), title='标题', body_md=None, kind=None, tags=None, content_version=3)
    sql, params = conn.calls[0]
    assert 'content_version = content_version + 1' in sql
    assert 'or content_version = %(content_version)s' in sql
    assert params['content_version'] == 3
    assert 'analysis_version =' not in sql


async def test_version_read_can_lock_row():
    conn = Connection()
    await records.get_item(conn, uuid4(), with_analysis=False, for_update=True)
    assert conn.calls[0][0].strip().endswith('for update')


async def test_analysis_status_does_not_increment_content_version():
    conn = Connection()
    conn.rowcount = 1
    await records.set_analysis_status(conn, uuid4(), 'done')
    assert 'content_version' not in conn.calls[0][0]


class DB:
    @asynccontextmanager
    async def tx(self, user_id):
        yield object()


async def test_stale_patch_409_before_any_write_or_enqueue(monkeypatch):
    read = AsyncMock(return_value={'content_version': 4, 'body_md': '当前'})
    write = AsyncMock()
    enqueue = AsyncMock()
    monkeypatch.setattr(records, 'get_item', read)
    monkeypatch.setattr(records, 'patch_item', write)
    monkeypatch.setattr(items.infra_repo, 'enqueue', enqueue)
    with pytest.raises(items.ContentConflict) as caught:
        await items.patch_item(uuid4(), ItemPatchIn(bodyMd='本地稿', contentVersion=3), auth=type('Auth', (), {'id': uuid4()})(), db=DB())
    assert caught.value.status_code == 409
    assert caught.value.code == 'content_conflict'
    assert caught.value.detail == {'contentVersion': 4}
    assert read.call_args.kwargs['for_update'] is True
    write.assert_not_called()
    enqueue.assert_not_called()


def test_legacy_patch_and_camel_version_compatible():
    assert ItemPatchIn(title='旧调用').content_version is None
    assert ItemPatchIn(contentVersion=2).content_version == 2
