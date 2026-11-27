"""标题锁定标记。

Revision ID: 0011_title_pinned
Revises: 0010_qa_artifacts
Create Date: 2026-11-25

记一笔时用户手填的标题只锁标题，不锁类型和标签；
原来的 user_pinned 是「用户手改过任意元数据」的粗粒度标记，
无法区分「只手填了标题」和「整条都手改过」，所以单独加一列。
"""

from __future__ import annotations

from alembic import op

revision = "0011_title_pinned"
down_revision = "0010_qa_artifacts"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "alter table items add column if not exists "
        "title_pinned boolean not null default false"
    )


def downgrade() -> None:
    op.execute("alter table items drop column if exists title_pinned")
