"""记录用户编辑版本，独立于后台分析版本。"""
from alembic import op

revision = "0014_item_content_version"
down_revision = "0013_digest_jobs"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("alter table items add column content_version bigint not null default 1 check (content_version > 0)")


def downgrade() -> None:
    op.execute("alter table items drop column content_version")
