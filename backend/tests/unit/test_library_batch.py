"""资料库批量操作与解析取消的边界。"""
from uuid import uuid4

from app.repo import library


class Conn:
    def __init__(self, row=None, rows=None):
        self.row = row
        self.rows = rows or []
        self.calls = []

    async def execute(self, sql, params=None):
        self.calls.append((sql, params))
        return self

    async def fetchone(self):
        return self.row

    async def fetchall(self):
        return self.rows


async def test_batch_move_can_clear_collection():
    item = uuid4()
    conn = Conn(rows=[{"id": item}])
    done = await library.batch_move_files(conn, [item], None)
    assert done == [item]
    sql, params = conn.calls[-1]
    assert "kind = 'file'" in sql and "deleted_at is null" in sql
    assert params[0] is None


async def test_cancel_queued_ingest_three_states():
    item, user = uuid4(), uuid4()

    no_job = Conn(row=None)
    assert await library.cancel_queued_ingest(no_job, item, user) == "none"

    running = Conn(row={"id": 7, "locked_at": "2026-12-04T00:00:00Z"})
    assert await library.cancel_queued_ingest(running, item, user) == "running"
    # 已开始的任务不能被"完成"掉，不能产生任何更新
    assert len(running.calls) == 1

    queued = Conn(row={"id": 8, "locked_at": None})
    assert await library.cancel_queued_ingest(queued, item, user) == "cancelled"
    sql, params = queued.calls[-1]
    assert "finished_at = now()" in sql and params == (8,)
