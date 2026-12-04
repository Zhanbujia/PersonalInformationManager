"""仅用连接级临时表验证真实 PostgreSQL SQL，不更改业务表或迁移版本。"""
import os
from datetime import date
from pathlib import Path
from uuid import uuid4

import psycopg
import pytest
from psycopg.rows import dict_row

from app.config import Settings
from app.repo import digests as repo

pytestmark = pytest.mark.skipif(not os.getenv("RUN_DIGEST_DB_TESTS"),
                                reason="需显式设置 RUN_DIGEST_DB_TESTS=1")


async def test_real_postgres_digest_jobs_and_pagination():
    root = Path(__file__).resolve().parents[3]
    settings = Settings(_env_file=(root / '.env', root / 'backend' / '.env'))
    conn = await psycopg.AsyncConnection.connect(settings.effective_worker_database_url,
                                                row_factory=dict_row, connect_timeout=3)
    try:
        # 同名临时表遮蔽业务表，任何写入都只发生于本连接。
        await conn.execute("""
            create temp table jobs (
                id bigserial primary key, kind text, payload jsonb, max_attempts int,
                attempts int default 0, finished_at timestamptz, last_error text, result jsonb);
            create unique index test_digest_request on jobs
                ((payload->>'userId'), (payload->>'requestKey'))
                where kind = 'digest' and payload->>'requestKey' is not null;
            create temp table digests (
                id uuid primary key, user_id uuid, kind text, period_start date, period_end date,
                content_md text, stats jsonb, action_items jsonb, model text, prompt_version text,
                stale boolean default false, created_at timestamptz default now(),
                source_job_id bigint unique references jobs(id));
        """)
        owner, other = uuid4(), uuid4()
        args = {"user_id": owner, "kind": "weekly", "start": date(2026, 11, 1),
                "end": date(2026, 11, 7), "request_key": "persisted-request"}
        job = await repo.enqueue_digest(conn, **args)
        assert await repo.enqueue_digest(conn, **args) == job
        assert (await repo.job_progress(conn, job, owner))["id"] == job
        assert await repo.job_progress(conn, job, other) is None
        another = await repo.enqueue_digest(conn, **{**args, "user_id": other})
        assert another != job
        await conn.execute("update jobs set kind = 'ingest' where id = %s", (another,))
        assert await repo.job_progress(conn, another, other) is None
        # SQL 排序与 offset 在真实数据库执行，租户函数只建在临时 schema。
        await conn.execute("create function pg_temp.current_user_id() returns uuid language sql "
                           "as $$ select current_setting('app.user_id')::uuid $$")
        await conn.execute("set local search_path = pg_temp, public")
        await conn.execute("select set_config('app.user_id', %s, true)", (str(owner),))
        ids = sorted([uuid4(), uuid4(), uuid4()], reverse=True)
        for id in ids:
            await conn.execute("insert into digests (id, user_id, content_md) values (%s, %s, '')",
                               (id, owner))
        page = await repo.list_digests(conn, limit=1, offset=1)
        assert [row["id"] for row in page] == [ids[1]]
        await conn.execute("update digests set source_job_id = %s where id = %s", (job, ids[0]))
        assert await repo.digest_for_job(conn, job) == ids[0]
    finally:
        await conn.rollback()
        await conn.close()
