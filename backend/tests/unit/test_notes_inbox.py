"""「笔记必须有归属」这条不变量的护栏。

左栏的「未分类」入口已经删掉，所以下面两件事必须一直成立：

1. 新建笔记时没指定笔记本，后端要落到一本真实存在的笔记本（没有就建收件箱），
   否则笔记写进去了但界面上谁也看不见；
2. 删除笔记本时先把笔记移交给保底本，不能靠 FK 的 `on delete set null` 把笔记变成孤儿。

这两条都要连数据库才能跑端到端，这里用源码契约锁住实现不被改回去
（和 `test_note_images` 里「路径自证」是同一类做法）。
"""

from __future__ import annotations

import inspect
from pathlib import Path

from app.api import notes as notes_api
from app.repo import notes as notes_repo

MIGRATION = (
    Path(__file__).resolve().parents[2]
    / "alembic"
    / "versions"
    / "0018_inbox_notebook.py"
)


def test_migration_exists_and_assigns_orphans():
    text = MIGRATION.read_text(encoding="utf-8")
    assert "收件箱" in text
    # 必须真的把 null 归属的笔记挂进去，而不只是建一本空笔记本
    assert "update notes" in text
    assert "notebook_id is null" in text


def test_default_notebook_creates_inbox_when_empty():
    src = inspect.getsource(notes_repo.default_notebook_id)
    assert "insert into notebooks" in src
    assert notes_repo.INBOX_NOTEBOOK in src


def test_create_note_falls_back_to_default_notebook():
    src = inspect.getsource(notes_api.create_note)
    assert "default_notebook_id" in src
    # 兜底结果必须真的传给插入语句，否则等于没兜
    assert "notebook_id=notebook_id" in src


def test_delete_notebook_hands_notes_over_before_delete():
    src = inspect.getsource(notes_repo.delete_notebook)
    # 先移交、再删本：顺序反了笔记就会变孤儿
    assert src.index("update notes") < src.index("delete from notebooks")
    assert '"last"' in src


def test_delete_notebook_reports_last_notebook():
    src = inspect.getsource(notes_api.delete_notebook)
    assert '"last"' in src
    assert "至少保留一个笔记本" in src
