from __future__ import annotations

from uuid import UUID

from app.agents.ingest.pipeline import _idem


USER_ID = UUID("11111111-1111-1111-1111-111111111111")
ITEM_A = UUID("aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa")
ITEM_B = UUID("bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb")


def test_ingest_idempotency_is_scoped_to_item() -> None:
    key_a = _idem(USER_ID, ITEM_A, "analyze", "same-hash")
    key_b = _idem(USER_ID, ITEM_B, "analyze", "same-hash")

    assert key_a != key_b
    assert str(ITEM_A) in key_a


def test_ingest_idempotency_includes_prompt_version() -> None:
    key = _idem(USER_ID, ITEM_A, "analyze", "hash")
    assert key.count(":") >= 5
