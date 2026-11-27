"""手填标题只锁标题，不锁类型和标签。"""

from __future__ import annotations

from uuid import UUID

import pytest

from app.agents.ingest.pipeline import INGEST_METADATA_SQL
from app.api.items import _base_name
from app.repo import records as records_repo

ITEM_ID = UUID("00000000-0000-0000-0000-000000000001")


class _Cursor:
    async def fetchone(self) -> dict:
        return {
            "id": ITEM_ID,
            "analysis_status": "pending",
            "captured_at": "2026-11-25T00:00:00+00:00",
            "body_hash": "hash",
        }


class _Conn:
    def __init__(self) -> None:
        self.calls: list[tuple[str, tuple | dict | None]] = []

    async def execute(self, sql: str, params: tuple | dict | None = None) -> _Cursor:
        self.calls.append((sql, params))
        return _Cursor()


def _create(conn: _Conn, **overrides):
    args = dict(
        user_id=UUID("00000000-0000-0000-0000-000000000002"),
        kind="note",
        raw_input="正文",
        body_md="正文",
        content_hash="hash",
        search_text="正文",
        source_channel="web",
        source_url=None,
        title="手填标题",
    )
    args.update(overrides)
    return records_repo.create_item(conn, **args)


@pytest.mark.asyncio
async def test_manual_title_sets_title_pinned_only() -> None:
    conn = _Conn()
    await _create(conn, title_pinned=True)

    sql, params = conn.calls[0]
    assert "title_pinned" in sql
    assert isinstance(params, tuple)
    assert params[9] == "手填标题"
    assert params[10] is True


@pytest.mark.asyncio
async def test_blank_title_does_not_pin() -> None:
    conn = _Conn()
    await _create(conn, title=None)

    _, params = conn.calls[0]
    assert isinstance(params, tuple)
    assert params[10] is False


@pytest.mark.asyncio
async def test_editing_title_pins_it() -> None:
    conn = _Conn()
    await records_repo.patch_item(conn, ITEM_ID, title="改过的标题", body_md=None, kind=None, tags=None)

    sql, params = conn.calls[0]
    assert "title = %(title)s" in sql
    assert "title_pinned = true" in sql
    assert isinstance(params, dict) and params["title"] == "改过的标题"


@pytest.mark.asyncio
async def test_editing_multiple_metadata_fields_writes_user_pinned_once() -> None:
    """标题、类型、标签同一次保存时不能重复赋值 user_pinned。"""
    conn = _Conn()
    await records_repo.patch_item(
        conn,
        ITEM_ID,
        title="改过的标题",
        body_md=None,
        kind="idea",
        tags=["回归", "编辑"],
    )

    sql, params = conn.calls[0]
    assert sql.count("user_pinned = true") == 1
    assert isinstance(params, dict)
    assert params["kind"] == "idea"
    assert params["tags"] == ["回归", "编辑"]


def test_analysis_write_preserves_manual_title_but_still_sets_tags() -> None:
    assert "title_pinned or user_pinned" in INGEST_METADATA_SQL
    assert "title = case when title_pinned or user_pinned or storage_key is not null" in INGEST_METADATA_SQL
    assert "tags = case when user_pinned then tags else %s end" in INGEST_METADATA_SQL
    assert "kind = case when user_pinned or storage_key is not null" in INGEST_METADATA_SQL


def test_upload_title_uses_original_file_name() -> None:
    assert _base_name("ACS.pdf") == "ACS.pdf"
    assert _base_name(r"C:\Users\me\Documents\ACS.pdf") == "ACS.pdf"
    assert _base_name("reports/2026/ACS.pdf") == "ACS.pdf"
