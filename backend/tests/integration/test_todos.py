"""真实 PostgreSQL 临时表回归：不修改业务表，最终回滚。"""
import os
from pathlib import Path
from uuid import uuid4

import psycopg
import pytest
from psycopg.rows import dict_row

from app.config import Settings
from app.repo import todos

pytestmark = pytest.mark.skipif(not os.getenv('RUN_TODO_DB_TESTS'), reason='需显式设置 RUN_TODO_DB_TESTS=1')


async def test_real_postgres_paging_count_idempotency_and_toggle():
    root = Path(__file__).resolve().parents[3]
    settings = Settings(_env_file=(root / '.env', root / 'backend' / '.env'))
    conn = await psycopg.AsyncConnection.connect(
        settings.effective_worker_database_url, row_factory=dict_row, connect_timeout=3
    )
    try:
        await conn.execute('''create temp table todos (
            id uuid primary key default gen_random_uuid(), user_id uuid not null,
            text text not null, status text default 'open', due_date date,
            priority int default 2, source_item_id uuid, source_quote text, client_id text,
            created_at timestamptz default now(), done_at timestamptz,
            unique(user_id, client_id))''')
        user_id, other_id = uuid4(), uuid4()
        await conn.execute("select set_config('app.user_id', %s, true)", (str(user_id),))
        await conn.execute('''insert into todos (user_id, text, due_date)
            select %s, '分页-' || n, current_date from generate_series(1, 701) n''', (user_id,))
        await conn.execute("insert into todos (user_id, text) values (%s, '其他账号')", (other_id,))
        assert await todos.count_todos(conn) == 701
        seen = []
        for offset in range(0, 701, 50):
            rows = await todos.list_todos(conn, limit=50, offset=offset)
            grouped = await todos.group_for_review(conn, limit=50, offset=offset)
            assert [r['id'] for r in grouped] == [r['id'] for r in rows]
            seen.extend(r['id'] for r in rows)
        assert len(seen) == len(set(seen)) == 701
        assert await todos.list_todos(conn, offset=750) == []
        args = {"user_id": user_id, "text": "重试", "due_date": None, "priority": 2,
                "source_item_id": None, "source_quote": None, "client_id": "same-operation"}
        first = await todos.create_todo(conn, **args)
        assert (await todos.create_todo(conn, **args))['id'] == first['id']
        assert await todos.count_todos(conn) == 702
        updated = await todos.patch_todo(conn, first['id'], status='done')
        assert updated['done_at'] is not None
        assert await todos.count_todos(conn) == 701
    finally:
        await conn.rollback()
        await conn.close()
