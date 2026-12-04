"""回顾行动建议的采纳记录。

一条建议「已加入待办」后要能再回来看到状态，不能只存在前端内存里。
按 (digest_id, index) 记录对应 todo，重新进入页面即可恢复。

用 jsonb 而不是新表：digests 已有 RLS，避免再为一对多关系补策略与授权；
写入在同一条摘要行上做行锁，冲突面很小。
"""
from alembic import op

revision = "0015_digest_actions"
down_revision = "0014_item_content_version"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "alter table digests add column if not exists "
        "adopted_actions jsonb not null default '[]'::jsonb"
    )


def downgrade() -> None:
    op.execute("alter table digests drop column if exists adopted_actions")
