"""collections: 支持多级层级（树形分类）

Revision ID: 0006_collections_tree
Revises: 0005_chat_attachments
Create Date: 2026-10-21

把"一级文件夹"升级为可嵌套的"分类树"：
- 新增 `parent_id`（自引用），`on delete restrict` 保证有子分类时不能直接删父分类；
- 唯一约束从 `(user_id, lower(name))` 改为 `(user_id, lower(name), 同父)`，
  这样不同分支下可以同名（更符合树的自然直觉），同时根层仍全局唯一；
- 加了 `(user_id, parent_id)` 索引便于按父展开与判断是否有子节点。

层级深度由应用层在 `repo/library.py` 里限制（默认 ≤4 层），这里不落 depth 列，
查询时用递归 CTE 现算。
"""

from __future__ import annotations

from alembic import op

revision = "0006_collections_tree"
down_revision = "0005_chat_attachments"
branch_labels = None
depends_on = None

# 根层（parent_id 为 NULL）需要一个哨兵值来保持唯一约束的"根内全局唯一"
_ZERO = "00000000-0000-0000-0000-000000000000"

_UPGRADE = f"""
alter table collections
    add column if not exists parent_id uuid
    references collections(id) on delete restrict;

drop index if exists collections_user_name;
create unique index if not exists collections_user_name
    on collections (user_id, lower(name), coalesce(parent_id, '{_ZERO}'::uuid));

create index if not exists collections_user_parent
    on collections (user_id, parent_id);
"""

_DOWNGRADE = """
drop index if exists collections_user_parent;
drop index if exists collections_user_name;
alter table collections drop column if exists parent_id;
create unique index if not exists collections_user_name
    on collections (user_id, lower(name));
"""


def _exec(sql: str) -> None:
    # 多语句必须走简单查询协议；带参数会切到扩展协议并报 "cannot insert multiple commands"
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
