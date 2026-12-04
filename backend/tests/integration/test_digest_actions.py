"""真实 PostgreSQL 上验证「建议→待办」关联的写入与状态回填。"""
import os
from pathlib import Path
from uuid import uuid4

import psycopg
import pytest
from psycopg.rows import dict_row

from app.config import Settings
from app.repo import digests as repo

pytestmark = pytest.mark.skipif(
    not os.getenv("RUN_DIGEST_DB_TESTS"), reason="需显式设置 RUN_DIGEST_DB_TESTS=1"
)


async def test_adopt_action_persists_and_joins_todo_status():
    root = Path(__file__).resolve().parents[3]
    settings = Settings(_env_file=(root / ".env", root / "backend" / ".env"))
    conn = await psycopg.AsyncConnection.connect(
        settings.effective_worker_database_url, row_factory=dict_row, connect_timeout=3
    )
    try:
        await conn.execute("""
            create temp table digests (
                id uuid primary key, action_items jsonb,
                adopted_actions jsonb not null default '[]'::jsonb);
            create temp table todos (
                id uuid primary key, status text, text text);
        """)
        digest_id, todo_id = uuid4(), uuid4()
        await conn.execute(
            "insert into digests (id, action_items) values (%s, %s::jsonb)",
            (str(digest_id), '[{"text": "跟进 A"}]'),
        )
        await conn.execute(
            "insert into todos (id, status, text) values (%s, 'open', '跟进 A')",
            (str(todo_id),),
        )

        entry = await repo.adopt_action(conn, digest_id, 0, todo_id)
        assert entry and entry["index"] == 0
        # 重复提交同一序号不追加第二条
        again = await repo.adopt_action(conn, digest_id, 0, todo_id)
        assert again == entry

        row = await (await conn.execute(
            "select adopted_actions from digests where id = %s", (str(digest_id),)
        )).fetchone()
        assert len(row["adopted_actions"]) == 1

        states = await repo.action_states(conn, [{"id": digest_id, "adopted_actions": row["adopted_actions"]}])
        assert states[str(digest_id)][0]["todoStatus"] == "open"
        assert states[str(digest_id)][0]["todoText"] == "跟进 A"

        # 序号越界不写脏数据
        assert await repo.adopt_action(conn, digest_id, 5, todo_id) is None
    finally:
        await conn.rollback()
        await conn.close()
