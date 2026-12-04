"""真实 PostgreSQL 上验证批量移动/删除与取消排队解析。

用连接级临时表遮蔽业务表，结束后回滚；改不到真实数据，也不依赖迁移版本。
"""
import os
from pathlib import Path
from uuid import uuid4

import psycopg
import pytest
from psycopg.rows import dict_row

from app.config import Settings
from app.repo import library

pytestmark = pytest.mark.skipif(
    not os.getenv("RUN_LIBRARY_DB_TESTS"), reason="需显式设置 RUN_LIBRARY_DB_TESTS=1"
)


async def test_batch_ops_and_cancel_on_real_postgres():
    root = Path(__file__).resolve().parents[3]
    settings = Settings(_env_file=(root / ".env", root / "backend" / ".env"))
    conn = await psycopg.AsyncConnection.connect(
        settings.effective_worker_database_url, row_factory=dict_row, connect_timeout=3
    )
    try:
        await conn.execute("""
            create temp table items (
                id uuid primary key, kind text, collection_id uuid,
                deleted_at timestamptz, updated_at timestamptz,
                ingest_stage text, analysis_status text, ingest_progress int,
                ingest_finished_at timestamptz);
            create temp table jobs (
                id bigserial primary key, kind text, payload jsonb,
                locked_at timestamptz, finished_at timestamptz, result jsonb);
        """)
        a, b, folder = uuid4(), uuid4(), uuid4()
        await conn.execute(
            "insert into items (id, kind) values (%s, 'file'), (%s, 'file'), (%s, 'note')",
            (str(a), str(b), str(uuid4())),
        )
        moved = await library.batch_move_files(conn, [a, b], folder)
        assert set(moved) == {a, b}
        assert (await (await conn.execute(
            "select collection_id from items where id = %s", (str(a),)
        )).fetchone())["collection_id"] == folder

        deleted = await library.batch_delete_files(conn, [a, b])
        assert len(deleted) == 2
        assert await library.batch_delete_files(conn, [a, b]) == []

        item, user = uuid4(), uuid4()
        await conn.execute(
            "insert into jobs (kind, payload) values ('ingest', %s::jsonb)",
            (f'{{"itemId": "{item}", "userId": "{user}"}}',),
        )
        assert await library.cancel_queued_ingest(conn, item, user) == "cancelled"
        assert await library.cancel_queued_ingest(conn, item, user) == "none"

        await conn.execute(
            "insert into jobs (kind, payload, locked_at) values ('ingest', %s::jsonb, now())",
            (f'{{"itemId": "{item}", "userId": "{user}"}}',),
        )
        assert await library.cancel_queued_ingest(conn, item, user) == "running"

        await conn.execute(
            "insert into items (id, kind) values (%s, 'file')", (str(item),)
        )
        await library.mark_ingest_cancelled(conn, item)
        row = await (await conn.execute(
            "select ingest_stage, analysis_status from items where id = %s", (str(item),)
        )).fetchone()
        assert row["ingest_stage"] == "skipped"
        assert row["analysis_status"] == "skipped"
    finally:
        await conn.rollback()
        await conn.close()
