"""文件记录标题回到原始文件名。

Revision ID: 0012_file_titles
Revises: 0011_title_pinned
Create Date: 2026-11-25

上传时早期只存了去扩展名的 stem，随后入库分析又把 title 覆盖成模型生成的标题，
资料库列表就看不到用户认识的文件名了。这里把未被用户手改过的文件标题
回填成 file_name，并锁住标题；用户手改过的文件保持原样。
"""

from __future__ import annotations

from alembic import op

revision = "0012_file_titles"
down_revision = "0011_title_pinned"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        update items
           set title = case when user_pinned then title else file_name end,
               title_pinned = true
         where kind = 'file'
           and file_name is not null
        """
    )


def downgrade() -> None:
    # 数据回填不可逆：模型原标题没有单独留存（只在 item_analyses.raw_json 里），
    # 这里只撤销标题锁，不强行编造旧标题。
    op.execute("update items set title_pinned = false where kind = 'file'")
