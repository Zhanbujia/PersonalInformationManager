"""「笔记」页的口径回归：文件只在资料库，不混进文字记录。

钉两条契约：
1. `/items?excludeKind=file` 必须把条件真正拼进 SQL 并绑定参数；
2. 概览统计必须同时给出笔记数（非文件）与文件数，侧栏徽记才不会显示 47
   而点进去只剩 2 条。
"""

from __future__ import annotations

import pytest

from app.repo import overview as overview_repo
from app.repo import records as records_repo


class _Cursor:
    def __init__(self, row: dict | None = None, rows: list[dict] | None = None) -> None:
        self.row = row
        self.rows = rows

    async def fetchone(self) -> dict | None:
        return self.row

    async def fetchall(self) -> list:
        return self.rows or []


class _Conn:
    def __init__(self, rows: list[dict] | None = None) -> None:
        self.calls: list[tuple[str, dict | None]] = []
        self.rows = rows or [{}]

    async def execute(self, sql: str, params: dict | None = None) -> _Cursor:
        self.calls.append((sql, params))
        idx = min(len(self.calls) - 1, len(self.rows) - 1)
        if len(self.calls) == 1:
            return _Cursor(self.rows[idx])
        return _Cursor(rows=self.rows[1:])


@pytest.mark.asyncio
async def test_exclude_kind_filters_both_count_and_page() -> None:
    conn = _Conn([{"n": 3}, {}])
    await records_repo.list_items(conn, limit=30, offset=0, exclude_kind="file")

    assert len(conn.calls) == 2
    for sql, params in conn.calls:
        assert "kind <> %(exclude_kind)s" in sql
        assert params is not None and params["exclude_kind"] == "file"


@pytest.mark.asyncio
async def test_no_exclude_kind_leaves_query_clean() -> None:
    conn = _Conn([{"n": 3}, {}])
    await records_repo.list_items(conn, limit=30, offset=0)

    for sql, params in conn.calls:
        assert "exclude_kind" not in sql
        assert not params or "exclude_kind" not in params


@pytest.mark.asyncio
async def test_overview_reports_notes_separately_from_files() -> None:
    conn = _Conn()
    data = await overview_repo.overview(conn)

    count_sql = conn.calls[0][0]
    assert "as notes_total" in count_sql
    assert "as notes_week" in count_sql
    assert "as files_total" in count_sql
    # 笔记口径排除文件；文件口径只数 file，两者不能混用
    assert "kind <> 'file'" in count_sql
    assert "notesTotal" in data and "notesWeek" in data


@pytest.mark.asyncio
async def test_list_items_carries_latest_analysis_summary() -> None:
    """便签正面必须用 AI 摘要，不能拿 bodyMd 前 110 字冒充摘要。"""
    row = {
        "id": "00000000-0000-0000-0000-000000000001",
        "a_summary": "记录了用 AI 改代码时的隐患",
        "a_key_points": [{"quote": "代码的问题", "start": 0, "end": 5}],
        "a_todos_extracted": [],
        "a_confidence": 0.9,
        "a_model": "test-model",
        "a_version": 2,
        "a_created_at": "2026-11-25T00:00:00+00:00",
    }
    conn = _Conn([{"n": 1}, row])
    rows, total = await records_repo.list_items(conn, limit=30, offset=0)

    assert total == 1
    assert "left join lateral" in conn.calls[1][0]
    assert "source_hash = i.body_hash" in conn.calls[1][0]
    assert rows[0]["analysis"]["summary"] == "记录了用 AI 改代码时的隐患"
    assert rows[0]["analysis"]["version"] == 2
    assert "a_summary" not in rows[0]


@pytest.mark.asyncio
async def test_list_items_without_analysis_keeps_null() -> None:
    conn = _Conn([{"n": 1}, {"id": "00000000-0000-0000-0000-000000000002"}])
    rows, _ = await records_repo.list_items(conn, limit=30, offset=0)
    assert rows[0]["analysis"] is None
