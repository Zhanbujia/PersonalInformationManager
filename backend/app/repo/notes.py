"""笔记：笔记本树、长文与版本。

与 `repo/records.py` 的区别（别把两者混起来）：

- 备忘录（items）是**碎片**：正文一变就重建分析、向量与关联，检索走 `items.search_text`；
- 笔记（notes）是**人工组织的长文**：正文变化只更新投影字段与版本号，
  不触发任何模型调用，也不进「问一句」的检索范围。

正文真值是 `body_html`（富文本编辑器直出）。`body_text` / `search_text` / `excerpt` /
`word_count` 都是同一事务里算出来的派生列，任何时候都可以由 `body_html` 重建。
"""

from __future__ import annotations

import html as html_lib
import re
from typing import Any
from uuid import UUID

from psycopg import AsyncConnection

from app.infra.textproc import segment

# 笔记本最大层级（根=0），与资料库保持一致的直觉，避免无限套娃
MAX_NOTEBOOK_DEPTH = 3

# 笔记长度上限：单篇 200 万字符（约 400 万字节），够写一本书的一章；
# 再大就不是「笔记」而是文件了，应该走资料库上传。
MAX_NOTE_BODY = 2_000_000

# 摘要在列表里展示，取前 140 字（含标点时不会把一句话截成两半太多）
EXCERPT_CHARS = 140

# 同一篇笔记的版本快照最小间隔：频繁自动保存时覆盖上一条，而不是每 800ms 存一份
REVISION_INTERVAL = "5 minutes"

LIST_COLUMNS = """
    id, notebook_id, title, excerpt, word_count, tags, pinned,
    content_version, created_at, updated_at
"""

# 块级结束标签要变成换行，否则整篇正文会粘成一行，摘要和搜索都会失真
_BLOCK_BREAK = re.compile(
    r"(?i)<\s*(?:br|/p|/div|/li|/h[1-6]|/tr|/blockquote|/pre|/ul|/ol|/table)\s*/?\s*>"
)
_TAG = re.compile(r"(?s)<[^>]*>")
_BLANK_LINES = re.compile(r"\n{3,}")
_SPACES = re.compile(r"[ \t\u00a0]+")


def html_to_text(html: str) -> str:
    """把编辑器产出的 HTML 抽成纯文本。

    顺序不能反：**先去标签再反转义**。反过来的话，正文里字面写着 `&lt;script&gt;`
    会被还原成真标签，再被当作结构删掉（甚至进入导出文件）。
    """
    if not html:
        return ""
    s = _BLOCK_BREAK.sub("\n", html)
    s = _TAG.sub("", s)
    s = html_lib.unescape(s)
    s = s.replace("\r\n", "\n").replace("\r", "\n")
    s = _SPACES.sub(" ", s)
    s = "\n".join(line.strip() for line in s.split("\n"))
    return _BLANK_LINES.sub("\n\n", s).strip()


def text_stats(html: str) -> dict[str, Any]:
    """由正文派生出的四个字段，保存时一次算好。"""
    text = html_to_text(html)
    # 字数按「非空白字符」计：中文一个字算一个，英文按字符也算一个，
    # 与飞书/语雀的「字数」口径接近，且不受换行与缩进干扰。
    word_count = len(re.sub(r"\s+", "", text))
    flattened = re.sub(r"\s+", " ", text).strip()
    excerpt = flattened[:EXCERPT_CHARS]
    return {
        "body_text": text,
        "search_text": segment(text) if text else "",
        "excerpt": excerpt,
        "word_count": word_count,
    }


# ------------------------------------------------------------------ 笔记本


async def list_notebooks(conn: AsyncConnection) -> list[dict]:
    """整棵笔记本树（扁平返回，前端自行组装）。

    每个节点带 `noteCount`（本层直接笔记数，不含子层）与 `hasChildren`，
    前端据此决定是否画展开箭头——不要在客户端靠名字猜层级。
    """
    cur = await conn.execute(
        """
        select b.id, b.name, b.parent_id, b.sort_order, b.created_at, b.updated_at,
               (select count(*) from notes n
                 where n.notebook_id = b.id and n.deleted_at is null) as note_count,
               exists (select 1 from notebooks c where c.parent_id = b.id) as has_children
        from notebooks b
        order by b.sort_order, lower(b.name)
        """
    )
    rows = await cur.fetchall()
    out: list[dict] = []
    for r in rows:
        out.append(
            {
                "id": r["id"],
                "name": r["name"],
                "parentId": r["parent_id"],
                "sortOrder": r["sort_order"],
                "noteCount": int(r["note_count"]),
                "hasChildren": bool(r["has_children"]),
                "createdAt": r["created_at"],
                "updatedAt": r["updated_at"],
            }
        )
    return out


async def notebook_depth(conn: AsyncConnection, notebook_id: UUID) -> int | None:
    cur = await conn.execute(
        """
        with recursive chain as (
            select id, parent_id, 0 as d from notebooks where id = %(id)s
          union all
            select b.id, b.parent_id, chain.d + 1
            from notebooks b join chain on b.id = chain.parent_id
        )
        select max(d) as depth from chain
        """,
        {"id": str(notebook_id)},
    )
    row = await cur.fetchone()
    if row is None or row["depth"] is None:
        return None
    return int(row["depth"])


async def create_notebook(
    conn: AsyncConnection, *, user_id: UUID, name: str, parent_id: UUID | None
) -> dict | None:
    """建笔记本；同父同名返回 None（由 API 转 409）。"""
    if parent_id is not None:
        depth = await notebook_depth(conn, parent_id)
        if depth is None:
            return None
        if depth + 1 > MAX_NOTEBOOK_DEPTH:
            raise ValueError(f"笔记本最多 {MAX_NOTEBOOK_DEPTH + 1} 层")

    cur = await conn.execute(
        """
        insert into notebooks (user_id, name, parent_id, sort_order)
        values (
            %(uid)s, %(name)s, %(pid)s,
            coalesce((select max(sort_order) + 1 from notebooks
                       where parent_id is not distinct from %(pid)s), 0)
        )
        on conflict do nothing
        returning id, name, parent_id, sort_order, created_at, updated_at
        """,
        {"uid": str(user_id), "name": name, "pid": str(parent_id) if parent_id else None},
    )
    row = await cur.fetchone()
    if row is None:
        return None
    return {
        "id": row["id"],
        "name": row["name"],
        "parentId": row["parent_id"],
        "sortOrder": row["sort_order"],
        "noteCount": 0,
        "hasChildren": False,
        "createdAt": row["created_at"],
        "updatedAt": row["updated_at"],
    }


INBOX_NOTEBOOK = "收件箱"


async def default_notebook_id(conn: AsyncConnection, *, user_id: UUID) -> UUID:
    """新建笔记的兜底归属：用户的第一本；一本都没有就建「收件箱」。

    「笔记可以没有笔记本」这个状态已经从前端消失了（左栏没有未分类入口），
    所以后端必须保证每次新建都落到一本真实存在的笔记本里——
    否则笔记会写进去但谁也看不见。
    """
    cur = await conn.execute("select id from notebooks order by sort_order, lower(name) limit 1")
    row = await cur.fetchone()
    if row is not None:
        return row["id"]

    cur = await conn.execute(
        """
        insert into notebooks (user_id, name, sort_order)
        values (%s, %s, 0)
        on conflict do nothing
        returning id
        """,
        (str(user_id), INBOX_NOTEBOOK),
    )
    row = await cur.fetchone()
    if row is not None:
        return row["id"]

    # 并发下另一笔刚插进去：`on conflict do nothing` 不返回行，重查一次
    cur = await conn.execute(
        "select id from notebooks where name = %s and parent_id is null limit 1",
        (INBOX_NOTEBOOK,),
    )
    row = await cur.fetchone()
    if row is None:
        raise ValueError("无法创建收件箱笔记本")
    return row["id"]


async def rename_notebook(conn: AsyncConnection, notebook_id: UUID, name: str) -> dict | None:
    cur = await conn.execute(
        """
        update notebooks set name = %(name)s, updated_at = now()
        where id = %(id)s
        returning id, name, parent_id, sort_order, created_at, updated_at
        """,
        {"id": str(notebook_id), "name": name},
    )
    row = await cur.fetchone()
    if row is None:
        return None
    return {
        "id": row["id"],
        "name": row["name"],
        "parentId": row["parent_id"],
        "sortOrder": row["sort_order"],
        "createdAt": row["created_at"],
        "updatedAt": row["updated_at"],
    }


async def delete_notebook(conn: AsyncConnection, notebook_id: UUID) -> str:
    """删笔记本（连同子笔记本），里面的笔记移交给「保底笔记本」。

    不能靠 FK 的 `on delete set null`：那会把笔记变成没有归属，而左栏已经
    没有「未分类」入口了——用户会以为笔记跟着一起删了。
    所以先找一本不在本次删除范围内的笔记本接手；一本都不剩时拒绝删除，
    保证任何笔记都还有地方待。

    返回 "ok" / "missing" / "last"。
    """
    cur = await conn.execute(
        """
        with recursive sub as (
            select id from notebooks where id = %s
            union all
            select b.id from notebooks b join sub on b.parent_id = sub.id
        )
        select id from sub
        """,
        (str(notebook_id),),
    )
    ids = [r["id"] for r in await cur.fetchall()]
    if not ids:
        return "missing"

    cur = await conn.execute(
        """
        select id from notebooks
         where not (id = any(%s::uuid[]))
         order by sort_order, lower(name)
         limit 1
        """,
        (ids,),
    )
    keeper = await cur.fetchone()
    if keeper is None:
        return "last"

    # 回收站里的笔记也一起移交：恢复时才不会回到一个已经删掉的笔记本
    await conn.execute(
        "update notes set notebook_id = %s where notebook_id = any(%s::uuid[])",
        (str(keeper["id"]), ids),
    )
    await conn.execute("delete from notebooks where id = any(%s::uuid[])", (ids,))
    return "ok"


MAX_ORDER_BATCH = 500


def normalize_notebook_order(ids: list[UUID], *, cap: int = MAX_ORDER_BATCH) -> list[UUID]:
    """拖拽排序的 id 序列：去重、限长，保持首次出现的顺序。

    去重不是洁癖：`with ordinality` 给同一行会赋两个序号（后者胜），
    重复 id 会让「拖到第 2 位」变成「拖到第 5 位」，用户看到的是「拖了没动」。
    """
    out: list[UUID] = []
    seen: set[UUID] = set()
    for i in ids:
        if i in seen:
            continue
        seen.add(i)
        out.append(i)
        if len(out) >= cap:
            break
    return out


async def reorder_notebooks(
    conn: AsyncConnection, *, parent_id: UUID | None, ids: list[UUID]
) -> int:
    """把同一父级下的笔记本按 `ids` 的顺序重排（0 起）。

    条件里带 `parent_id is not distinct from` 是必须的：前端只发同级 id，
    但接口可以被直接调用，跨级 id 若被接受就会把别人的子分类挪到别处，
    还会因为 `sort_order` 撞车出现「拖一个、乱一片」。不匹配的行直接不更新。
    """
    if not ids:
        return 0
    cur = await conn.execute(
        """
        update notebooks b
           set sort_order = v.ord, updated_at = now()
          from unnest(%(ids)s::uuid[]) with ordinality as v(id, ord)
         where b.id = v.id
           and b.parent_id is not distinct from %(pid)s::uuid
        """,
        {"ids": [str(i) for i in ids], "pid": None if parent_id is None else str(parent_id)},
    )
    return cur.rowcount


# --------------------------------------------------------------------- 笔记


async def list_notes(
    conn: AsyncConnection,
    *,
    limit: int,
    offset: int,
    notebook_id: UUID | None = None,
    uncategorized: bool = False,
    pinned: bool = False,
    tag: str | None = None,
    q: str | None = None,
    sort: str = "updated",
) -> tuple[list[dict], int]:
    where = ["deleted_at is null"]
    params: dict[str, Any] = {"limit": limit, "offset": offset}

    if uncategorized:
        where.append("notebook_id is null")
    elif notebook_id is not None:
        params["nid"] = str(notebook_id)
        where.append("notebook_id = %(nid)s")

    if pinned:
        where.append("pinned")

    # tags 是 text[]，`= any` 命中单个标签；不能写成 like，否则「读书」会带上「读书笔记」
    if tag:
        params["tag"] = tag
        where.append("%(tag)s = any(tags)")

    if q:
        params["q"] = f"%{q.strip()}%"
        # 标题与正文都搜；search_text 是 jieba 分词结果，中文按词也能命中
        where.append("(title ilike %(q)s or body_text ilike %(q)s)")

    order = "pinned desc, updated_at desc" if sort == "updated" else "pinned desc, created_at desc"
    clause = " and ".join(where)

    cur = await conn.execute(
        f"select {LIST_COLUMNS} from notes where {clause} order by {order} "
        "limit %(limit)s offset %(offset)s",
        params,
    )
    rows = await cur.fetchall()

    # 计数查询不能带 limit/offset 参数：psycopg 严格校验占位符与参数一一对应，
    # 多传的键会直接报错（列表查询那次的 params 里正好有这两个）
    count_params = {k: v for k, v in params.items() if k not in ("limit", "offset")}
    cur = await conn.execute(f"select count(*) as n from notes where {clause}", count_params)
    total_row = await cur.fetchone()
    return [_note_out(r) for r in rows], int(total_row["n"] if total_row else 0)


def backlink_pattern(note_id: UUID) -> str:
    """正文里指向某篇笔记的链接形态：`/notebooks?note=<id>`（见前端 noteLink.ts）。

    反向链接不做单独的关联表：链接就写在正文里，正文是唯一真值。
    多一张表就多一份「正文删了但关联还在」的失真来源。
    """
    return f"%note={note_id}%"


async def list_backlinks(conn: AsyncConnection, note_id: UUID, *, limit: int = 20) -> list[dict]:
    """哪些笔记的正文里链到了这一篇。

    `body_html like` 走的是顺序扫，但笔记库的量级（几百到几千篇、单篇几十 KB）
    远没到需要额外索引的地步；真到那天再加 trigram 索引，先不为假想负载加表。
    """
    cur = await conn.execute(
        f"select {LIST_COLUMNS} from notes "
        "where deleted_at is null and id <> %s and body_html like %s "
        "order by updated_at desc limit %s",
        (str(note_id), backlink_pattern(note_id), limit),
    )
    rows = await cur.fetchall()
    return [_note_out(r) for r in rows]


async def note_stats(conn: AsyncConnection) -> dict:
    """左侧栏那几个数字一次性取回来。

    分成四次 `limit=1` 的列表查询也能拿到 total，但那是四次往返加四次 count(*)；
    这里一条聚合查询同时算总数、置顶数、未分类数，回收站数顺手带上。
    """
    cur = await conn.execute(
        """
        select count(*) as total,
               count(*) filter (where pinned) as pinned,
               count(*) filter (where notebook_id is null) as uncategorized
        from notes where deleted_at is null
        """
    )
    row = await cur.fetchone()
    cur = await conn.execute("select count(*) as n from notes where deleted_at is not null")
    trash = await cur.fetchone()
    return {
        "total": int(row["total"] if row else 0),
        "pinned": int(row["pinned"] if row else 0),
        "uncategorized": int(row["uncategorized"] if row else 0),
        "trash": int(trash["n"] if trash else 0),
    }


def _note_out(r: dict) -> dict:    return {
        "id": r["id"],
        "notebookId": r["notebook_id"],
        "title": r["title"],
        "excerpt": r["excerpt"],
        "wordCount": r["word_count"],
        "tags": list(r["tags"] or []),
        "pinned": r["pinned"],
        "contentVersion": r["content_version"],
        "createdAt": r["created_at"],
        "updatedAt": r["updated_at"],
    }


async def get_note(conn: AsyncConnection, note_id: UUID, *, for_update: bool = False) -> dict | None:
    cur = await conn.execute(
        """
        select id, notebook_id, title, body_html, body_text, excerpt, word_count, tags,
               pinned, content_version, created_at, updated_at
        from notes where id = %s and deleted_at is null
        """
        + (" for update" if for_update else ""),
        (str(note_id),),
    )
    row = await cur.fetchone()
    if row is None:
        return None
    out = _note_out(row)
    out["bodyHtml"] = row["body_html"]
    out["bodyText"] = row["body_text"]
    return out


async def create_note(
    conn: AsyncConnection,
    *,
    user_id: UUID,
    title: str,
    body_html: str,
    notebook_id: UUID | None,
    tags: list[str] | None = None,
) -> dict:
    stats = text_stats(body_html)
    cur = await conn.execute(
        """
        insert into notes (user_id, notebook_id, title, body_html, body_text,
                           search_text, excerpt, word_count, tags)
        values (%(uid)s, %(nid)s, %(title)s, %(html)s, %(text)s,
                %(search)s, %(excerpt)s, %(wc)s, %(tags)s)
        returning id, notebook_id, title, excerpt, word_count, tags, pinned,
                  content_version, created_at, updated_at, body_html, body_text
        """,
        {
            "uid": str(user_id),
            "nid": str(notebook_id) if notebook_id else None,
            "title": title,
            "html": body_html,
            "text": stats["body_text"],
            "search": stats["search_text"],
            "excerpt": stats["excerpt"],
            "wc": stats["word_count"],
            "tags": list(tags or []),
        },
    )
    row = await cur.fetchone()
    out = _note_out(row)
    out["bodyHtml"] = row["body_html"]
    out["bodyText"] = row["body_text"]
    return out


async def update_note(
    conn: AsyncConnection,
    note_id: UUID,
    *,
    title: str | None = None,
    body_html: str | None = None,
    notebook_id: UUID | None = None,
    move_notebook: bool = False,
    pinned: bool | None = None,
    tags: list[str] | None = None,
    content_version: int | None = None,
) -> dict | None:
    """更新笔记。

    `content_version` 给了就做乐观锁：版本不匹配返回 None，由 API 区分 404 与 409。
    正文变更时同事务写一条版本快照（5 分钟内合并，避免自动保存把版本表刷爆）。
    """
    sets = ["updated_at = now()"]
    params: dict[str, Any] = {"id": str(note_id)}

    if title is not None:
        sets.append("title = %(title)s")
        params["title"] = title

    if body_html is not None:
        stats = text_stats(body_html)
        sets.extend(
            [
                "body_html = %(html)s",
                "body_text = %(text)s",
                "search_text = %(search)s",
                "excerpt = %(excerpt)s",
                "word_count = %(wc)s",
                "content_version = content_version + 1",
            ]
        )
        params.update(
            {
                "html": body_html,
                "text": stats["body_text"],
                "search": stats["search_text"],
                "excerpt": stats["excerpt"],
                "wc": stats["word_count"],
            }
        )

    if move_notebook:
        sets.append("notebook_id = %(nid)s")
        params["nid"] = str(notebook_id) if notebook_id else None

    if pinned is not None:
        sets.append("pinned = %(pinned)s")
        params["pinned"] = pinned

    if tags is not None:
        sets.append("tags = %(tags)s")
        params["tags"] = tags

    lock = ""
    if content_version is not None:
        lock = " and content_version = %(cv)s"
        params["cv"] = content_version

    cur = await conn.execute(
        f"""
        update notes set {", ".join(sets)}
        where id = %(id)s and deleted_at is null{lock}
        returning id, notebook_id, title, excerpt, word_count, tags, pinned,
                  content_version, created_at, updated_at, body_html, body_text
        """,
        params,
    )
    row = await cur.fetchone()
    if row is None:
        return None

    if body_html is not None:
        await _snapshot(conn, row)

    out = _note_out(row)
    out["bodyHtml"] = row["body_html"]
    out["bodyText"] = row["body_text"]
    return out


async def _snapshot(conn: AsyncConnection, row: dict) -> None:
    """写版本快照：距上一条不足 5 分钟就覆盖它，否则新增。

    这样连续敲字只留一条，隔一会儿再来才形成新的历史点。
    """
    cur = await conn.execute(
        f"""
        update note_revisions
           set title = %(title)s, body_html = %(html)s, body_text = %(text)s,
               content_version = %(cv)s, created_at = now()
         where id = (
             select id from note_revisions
              where note_id = %(nid)s
                and created_at > now() - interval '{REVISION_INTERVAL}'
              order by created_at desc limit 1
         )
        returning id
        """,
        {
            "nid": str(row["id"]),
            "title": row["title"],
            "html": row["body_html"],
            "text": row["body_text"],
            "cv": row["content_version"],
        },
    )
    if await cur.fetchone():
        return
    await conn.execute(
        """
        insert into note_revisions (note_id, user_id, title, body_html, body_text, content_version)
        select id, user_id, %(title)s, %(html)s, %(text)s, %(cv)s
        from notes where id = %(nid)s
        """,
        {
            "nid": str(row["id"]),
            "title": row["title"],
            "html": row["body_html"],
            "text": row["body_text"],
            "cv": row["content_version"],
        },
    )


async def list_revisions(conn: AsyncConnection, note_id: UUID, *, limit: int = 30) -> list[dict]:
    cur = await conn.execute(
        """
        select id, title, excerpt_from_text, content_version, created_at
        from (
            select id, title, content_version, created_at,
                   left(regexp_replace(body_text, '\\s+', ' ', 'g'), 140) as excerpt_from_text
            from note_revisions where note_id = %s
        ) t
        order by created_at desc limit %s
        """,
        (str(note_id), limit),
    )
    rows = await cur.fetchall()
    return [
        {
            "id": r["id"],
            "title": r["title"],
            "excerpt": r["excerpt_from_text"],
            "contentVersion": r["content_version"],
            "createdAt": r["created_at"],
        }
        for r in rows
    ]


async def get_revision(conn: AsyncConnection, revision_id: UUID) -> dict | None:
    cur = await conn.execute(
        """
        select id, note_id, title, body_html, body_text, content_version, created_at
        from note_revisions where id = %s
        """,
        (str(revision_id),),
    )
    row = await cur.fetchone()
    if row is None:
        return None
    return {
        "id": row["id"],
        "noteId": row["note_id"],
        "title": row["title"],
        "bodyHtml": row["body_html"],
        "bodyText": row["body_text"],
        "contentVersion": row["content_version"],
        "createdAt": row["created_at"],
    }


async def soft_delete_note(conn: AsyncConnection, note_id: UUID) -> bool:
    """软删除：笔记列表要能恢复到「最近删除」，物理删除只在清理任务里做。"""
    cur = await conn.execute(
        "update notes set deleted_at = now(), updated_at = now() "
        "where id = %s and deleted_at is null",
        (str(note_id),),
    )
    return cur.rowcount > 0


# ------------------------------------------------------------- 最近删除与标签


async def list_deleted_notes(
    conn: AsyncConnection, *, limit: int, offset: int
) -> tuple[list[dict], int]:
    """回收站列表。按删除时间倒序——刚删的应该在最上面，方便「删错了」立刻找回。"""
    cur = await conn.execute(
        f"""
        select {LIST_COLUMNS}, deleted_at from notes
        where deleted_at is not null
        order by deleted_at desc
        limit %(limit)s offset %(offset)s
        """,
        {"limit": limit, "offset": offset},
    )
    rows = await cur.fetchall()
    items = []
    for r in rows:
        out = _note_out(r)
        out["deletedAt"] = r["deleted_at"]
        items.append(out)

    cur = await conn.execute("select count(*) as n from notes where deleted_at is not null")
    total_row = await cur.fetchone()
    return items, int(total_row["n"] if total_row else 0)


async def restore_note(conn: AsyncConnection, note_id: UUID) -> bool:
    """从回收站恢复。只认已删除的记录，避免被拿来「复活」一篇还在的笔记。"""
    cur = await conn.execute(
        "update notes set deleted_at = null, updated_at = now() "
        "where id = %s and deleted_at is not null",
        (str(note_id),),
    )
    return cur.rowcount > 0


async def purge_note(conn: AsyncConnection, note_id: UUID) -> bool:
    """彻底删除（连同版本历史，note_revisions 是 on delete cascade）。

    条件里必须有 `deleted_at is not null`：否则这个接口就变成了
    「绕过回收站直接烧掉一篇活笔记」的入口。
    """
    cur = await conn.execute(
        "delete from notes where id = %s and deleted_at is not null", (str(note_id),)
    )
    return cur.rowcount > 0


async def purge_all_deleted(conn: AsyncConnection) -> int:
    cur = await conn.execute("delete from notes where deleted_at is not null")
    return cur.rowcount


# ------------------------------------------------------------------ 正文插图

# 单张图上限 8MB：够一张 4K 截图，再大就该先压一下——正文里塞原图会拖慢整篇渲染
MAX_IMAGE_BYTES = 8 * 1024 * 1024

# 只收浏览器与手机 WebView 都能直接显示的位图格式。
# **不收 SVG**：它内部可以带 `<script>`，而插图是以纯文件形式回给 `<img>` 的，
# 一旦哪天改成直接打开，就等于给了一个存储型 XSS 的口子。
IMAGE_MIME: dict[str, str] = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif": "image/gif",
    ".webp": "image/webp",
}

# 回收站保留期：超过这个天数的软删笔记在下一次访问回收站时被物理清理
TRASH_RETENTION_DAYS = 30


async def create_image(
    conn: AsyncConnection,
    *,
    user_id: UUID,
    storage_key: str,
    file_name: str,
    mime_type: str,
    byte_size: int,
) -> dict:
    cur = await conn.execute(
        """
        insert into note_images (user_id, storage_key, file_name, mime_type, byte_size)
        values (%s, %s, %s, %s, %s)
        returning id, file_name, mime_type, byte_size, created_at
        """,
        (str(user_id), storage_key, file_name, mime_type, byte_size),
    )
    row = await cur.fetchone()
    return {
        "id": row["id"],
        "fileName": row["file_name"],
        "mimeType": row["mime_type"],
        "byteSize": int(row["byte_size"]),
        "createdAt": row["created_at"],
    }


async def get_image(conn: AsyncConnection, image_id: UUID) -> dict | None:
    """取一张插图。RLS 限定了 user_id，调用方必须用签名里那个用户开事务。"""
    cur = await conn.execute(
        "select id, storage_key, file_name, mime_type, byte_size from note_images where id = %s",
        (str(image_id),),
    )
    row = await cur.fetchone()
    if row is None:
        return None
    return {
        "id": row["id"],
        "storageKey": row["storage_key"],
        "fileName": row["file_name"],
        "mimeType": row["mime_type"],
        "byteSize": int(row["byte_size"]),
    }


async def sweep_orphan_images(conn: AsyncConnection) -> list[str]:
    """清掉正文里已经没人引用的插图，返回要删的存储键（文件由调用方删）。

    引用判定是 `body_html like '%<uuid>%'`——插图 URL 里带的就是这个 id，
    而 id 是 uuid，不会作为子串意外命中别的正文。

    两条保险：
    1. 只清 **1 小时前** 创建的。刚粘上来还没等到自动保存（800ms 防抖）的图，
       在正文里当然还没有引用，这时候扫掉就是「图刚上传就没了」。
    2. 软删除的笔记仍然在 `notes` 表里，正文也还在，所以「回收站里的笔记」
       的图不会被误删——恢复后图片还在。

    LIKE 全表扫在个人库这个量级（几十篇）完全够用；真到了扫不动的规模，
    该上的是引用计数或倒排表，而不是加索引硬撑。
    """
    cur = await conn.execute(
        """
        delete from note_images i
        where i.created_at < now() - interval '1 hour'
          and not exists (
              select 1 from notes n
              where n.user_id = i.user_id
                and n.body_html like '%' || i.id::text || '%'
          )
        returning storage_key
        """
    )
    rows = await cur.fetchall()
    return [r["storage_key"] for r in rows]


async def purge_expired_notes(conn: AsyncConnection, *, days: int = TRASH_RETENTION_DAYS) -> int:
    """回收站过期清理（惰性执行），返回清掉的篇数。

    没有独立定时任务：worker 是队列驱动、没有周期调度器，为一个清理任务
    引一个调度框架不划算。改为「每次打开回收站先清一遍」——用户看到的就是
    「超过 30 天的已经不在了」，实际清理由任何一次访问顺带完成。
    版本历史随 `on delete cascade` 一起没。
    """
    cur = await conn.execute(
        "delete from notes where deleted_at is not null "
        "and deleted_at < now() - make_interval(days => %s)",
        (days,),
    )
    return cur.rowcount


async def list_tags(conn: AsyncConnection, *, limit: int = 100) -> list[dict]:
    """标签聚合，给筛选器和输入联想用。

    只统计未删除的笔记；`unnest` 展开数组后聚合，比在应用层遍历所有笔记省一次全表读。
    """
    cur = await conn.execute(
        """
        select tag, count(*) as n
        from notes, unnest(tags) as tag
        where deleted_at is null and tag <> ''
        group by tag
        order by n desc, tag
        limit %s
        """,
        (limit,),
    )
    rows = await cur.fetchall()
    return [{"tag": r["tag"], "count": int(r["n"])} for r in rows]
