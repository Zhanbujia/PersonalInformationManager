"""把「没有笔记本」的笔记收进「收件箱」。

背景：前端左栏把「未分类」这一组整个删掉了——它既不是笔记本、也不是筛选，
夹在树里只让人多一个要理解的概念。但笔记表仍允许 `notebook_id is null`，
删掉入口后这些笔记会变成「看不见但还在」的孤儿。

所以这里做一次性收编：
1. 对每个存在未分类笔记的用户，建一本根级「收件箱」（已有同名根级则复用）；
2. 把这些笔记挂进去。

之后新建笔记由接口兜底（`repo.default_notebook_id`），不会再产生 null。
`notebook_id` 列本身仍允许 null：FK 是 `on delete set null`，
真正的保险是删除笔记本时先把笔记移交给保底本（见 `repo.delete_notebook`）。
"""

from __future__ import annotations

from alembic import op

revision = "0018_inbox_notebook"
down_revision = "0017_note_images"
branch_labels = None
depends_on = None

# 排序放到最前：收件箱是兜底容器，不该混在用户自己排好的笔记本中间
_UPGRADE = """
insert into notebooks (user_id, name, sort_order)
select o.user_id, '收件箱',
       coalesce((select min(b.sort_order) - 1 from notebooks b where b.user_id = o.user_id), 0)
from (select distinct user_id from notes where notebook_id is null) o
where not exists (
    select 1 from notebooks b
     where b.user_id = o.user_id
       and b.parent_id is null
       and lower(btrim(b.name)) = '收件箱'
);

update notes n
   set notebook_id = b.id
  from notebooks b
 where n.notebook_id is null
   and b.user_id = n.user_id
   and b.parent_id is null
   and lower(btrim(b.name)) = '收件箱';
"""

# 不还原：把笔记重新变成无归属没有意义，也无法判断哪些是迁移前就没有的
_DOWNGRADE = """
select 1;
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
