"""使用连接临时表验证条件更新，不改业务数据和迁移版本。"""
import os
from pathlib import Path
from unittest.mock import AsyncMock
from uuid import uuid4

import psycopg
import pytest
from psycopg.rows import dict_row

from app.config import Settings
from app.repo import records

pytestmark = pytest.mark.skipif(not os.getenv('RUN_ITEM_DB_TESTS'), reason='需显式设置 RUN_ITEM_DB_TESTS=1')


async def test_real_postgres_content_version_conditional_update(monkeypatch):
    root = Path(__file__).resolve().parents[3]
    settings = Settings(_env_file=(root / '.env', root / 'backend' / '.env'))
    conn = await psycopg.AsyncConnection.connect(settings.effective_worker_database_url, row_factory=dict_row, connect_timeout=3)
    try:
        await conn.execute('''create temp table items (
            id uuid primary key, title text, title_pinned boolean default false,
            user_pinned boolean default false, content_version bigint not null default 1,
            analysis_version int default 1, analysis_status text, updated_at timestamptz,
            deleted_at timestamptz)''')
        item_id = uuid4()
        await conn.execute('insert into items (id) values (%s)', (item_id,))
        monkeypatch.setattr(records, 'get_item', AsyncMock(return_value={'id': item_id}))
        args = dict(title='首个编辑', body_md=None, kind=None, tags=None, content_version=1)
        assert await records.patch_item(conn, item_id, **args)
        assert await records.patch_item(conn, item_id, **{**args, 'title': '过期编辑'}) is None
        await records.set_analysis_status(conn, item_id, 'done')
        row = await (await conn.execute('select * from items')).fetchone()
        assert row['content_version'] == 2
        assert row['title'] == '首个编辑'
        assert row['analysis_version'] == 1
        assert await records.patch_item(conn, item_id, **{**args, 'content_version': 2})
    finally:
        await conn.rollback()
        await conn.close()
