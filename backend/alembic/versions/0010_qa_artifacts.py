"""qa_messages.artifacts：问一句生成并存入资料库的文件快照

Revision ID: 0010_qa_artifacts
Revises: 0009_ingest_progress
Create Date: 2026-11-05

问一句可以根据资料库文件生成说明/解读/总结文档与思维导图，生成物作为
`kind='file'` 记录存进资料库（source_channel='ai'）。这里只在消息上留一份
快照（itemId/标题/类型/文件夹），重新打开会话时仍能显示"已生成"卡片。
"""

from __future__ import annotations

from alembic import op

revision = "0010_qa_artifacts"
down_revision = "0009_ingest_progress"
branch_labels = None
depends_on = None

_UPGRADE = """
alter table qa_messages
    add column if not exists artifacts jsonb not null default '[]'::jsonb;
"""

_DOWNGRADE = """
alter table qa_messages drop column if exists artifacts;
"""


def _exec(sql: str) -> None:
    bind = op.get_bind()
    try:
        raw = bind.connection.dbapi_connection
        with raw.cursor() as cur:
            cur.execute(sql)
    except AttributeError:
        bind.exec_driver_sql(sql)


def upgrade() -> None:
    _exec(_UPGRADE)


def downgrade() -> None:
    _exec(_DOWNGRADE)
