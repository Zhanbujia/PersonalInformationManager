"""资料库：文件夹与文件列表的数据访问。

资料库只认 `kind='file'` 的记录；文件夹支持**多级嵌套**（分类树），最多 4 层。
所有函数接收一个已经 `SET LOCAL app.user_id` 的连接，**不再手写 user_id 条件**（RLS 兜底）。

列表只返回轻量投影（正文只取前 240 字作摘要），全文预览走 `GET /items/{id}`，
避免一次列表把几十篇大文档的正文全拉出来。
"""

from __future__ import annotations

from typing import Any
from uuid import UUID

from psycopg import AsyncConnection

from app.errors import InvalidInput

# 分类树最大深度（根=0，最多到第 4 层子分类）
MAX_COLLECTION_DEPTH = 4

# 列表投影：正文只取前缀，避免大字段拖慢列表
LIST_COLUMNS = """
    id, title, file_name, mime_type, file_size, file_ext, parse_error,
    analysis_status, analysis_version, user_pinned, collection_id,
    ingest_stage, ingest_progress,
    captured_at, updated_at, left(body_md, 240) as excerpt
"""


async def _collection_depth(conn: AsyncConnection, collection_id: UUID) -> int | None:
    """返回某分类的深度（根=0）；不存在返回 None。"""
    cur = await conn.execute(
        """
        with recursive chain as (
            select id, parent_id, 0 as d
            from collections
            where id = %(cid)s
          union all
            select c.id, c.parent_id, chain.d + 1
            from collections c
            join chain on c.id = chain.parent_id
        )
        select max(d) as depth from chain
        """,
        {"cid": str(collection_id)},
    )
    row = await cur.fetchone()
    if row is None or row["depth"] is None:
        return None
    return int(row["depth"])


async def list_collections(conn: AsyncConnection) -> list[dict]:
    """返回整棵分类树（扁平列表，前端自行组装）。

    每个节点含：id, name, parentId, depth, path(从根到本节点的名称数组),
    fileCount(本层直接文件数), hasChildren。
    """
    cur = await conn.execute(
        """
        with recursive tree as (
            select id, user_id, name, parent_id, 0 as depth,
                   array[name] as path, created_at
            from collections
            where user_id = current_user_id() and parent_id is null
          union all
            select c.id, c.user_id, c.name, c.parent_id, t.depth + 1,
                   t.path || c.name, c.created_at
            from collections c
            join tree t on c.parent_id = t.id
            where c.user_id = current_user_id()
        )
        select t.id, t.name, t.parent_id as parent_id, t.depth, t.path,
               t.created_at as created_at,
               (select count(*) from items i
                  where i.collection_id = t.id
                    and i.deleted_at is null
                    and i.kind = 'file') as file_count,
               exists (select 1 from collections cc
                         where cc.parent_id = t.id) as has_children
        from tree t
        order by t.depth asc, t.name asc
        """
    )
    rows = await cur.fetchall()
    return [
        {
            "id": r["id"],
            "name": r["name"],
            "parentId": r["parent_id"],
            "depth": int(r["depth"]),
            "path": list(r["path"]),
            "createdAt": r["created_at"],
            "fileCount": int(r["file_count"]),
            "hasChildren": bool(r["has_children"]),
        }
        for r in rows
    ]


async def create_collection(
    conn: AsyncConnection, *, user_id: UUID, name: str, parent_id: UUID | None = None
) -> dict | None:
    """新建分类。同名（同父下，忽略大小写）时返回 None；层级过深或父不存在抛错。"""
    if parent_id is not None:
        depth = await _collection_depth(conn, parent_id)
        if depth is None:
            raise InvalidInput("父分类不存在")
        if depth + 1 > MAX_COLLECTION_DEPTH:
            raise InvalidInput(f"分类层级过深，最多 {MAX_COLLECTION_DEPTH} 层")

    cur = await conn.execute(
        """
        insert into collections (user_id, name, parent_id)
        values (%s, %s, %s)
        on conflict do nothing
        returning id, name, created_at
        """,
        (str(user_id), name, None if parent_id is None else str(parent_id)),
    )
    return await cur.fetchone()


async def rename_collection(
    conn: AsyncConnection, collection_id: UUID, name: str
) -> dict | None:
    cur = await conn.execute(
        """
        update collections set name = %s, updated_at = now()
        where id = %s
        returning id, name, created_at
        """,
        (name, str(collection_id)),
    )
    return await cur.fetchone()


async def delete_collection(conn: AsyncConnection, collection_id: UUID) -> str:
    """删除分类。返回：'deleted' / 'has_children' / 'not_found'。

    有子分类时不允许直接删（避免误删整棵子树），需先处理子分类。
    该分类下的文件会先被挪回「未分类」（由调用方在 delete 前处理，见 api 层）。
    """
    cur = await conn.execute(
        "select 1 from collections where id = %s", (str(collection_id),)
    )
    if not await cur.fetchone():
        return "not_found"
    cur = await conn.execute(
        "select 1 from collections where parent_id = %s limit 1", (str(collection_id),)
    )
    if await cur.fetchone():
        return "has_children"
    # 文件先回未分类，再删分类
    await conn.execute(
        "update items set collection_id = null, updated_at = now() where collection_id = %s",
        (str(collection_id),),
    )
    cur = await conn.execute("delete from collections where id = %s", (str(collection_id),))
    return "deleted" if cur.rowcount > 0 else "not_found"


async def descendant_ids(conn: AsyncConnection, collection_id: UUID) -> list[UUID]:
    """返回某分类及其全部子孙分类的 id 列表（含自身），用于检索范围/整合。"""
    cur = await conn.execute(
        """
        with recursive sub as (
            select id from collections where id = %(cid)s
          union all
            select c.id from collections c join sub on c.parent_id = sub.id
        )
        select id from sub
        """,
        {"cid": str(collection_id)},
    )
    return [r["id"] for r in await cur.fetchall()]


async def expand_collection_ids(
    conn: AsyncConnection, collection_ids: list[UUID]
) -> list[UUID]:
    """把若干分类展开为"自身 + 全部子孙"的并集（去重），用于检索范围。"""
    out: list[UUID] = []
    seen: set[UUID] = set()
    for cid in collection_ids:
        for did in await descendant_ids(conn, cid):
            if did not in seen:
                seen.add(did)
                out.append(did)
    return out


async def uncategorized_count(conn: AsyncConnection) -> int:
    cur = await conn.execute(
        "select count(*) as n from items "
        "where deleted_at is null and kind = 'file' and collection_id is null"
    )
    return (await cur.fetchone())["n"]


async def list_files(
    conn: AsyncConnection,
    *,
    collection_id: str | None,
    uncategorized: bool,
    q: str | None,
    ext: str | None,
    limit: int,
    offset: int,
) -> tuple[list[dict], int]:
    where = ["deleted_at is null", "kind = 'file'"]
    params: dict[str, Any] = {}

    if uncategorized:
        where.append("collection_id is null")
    elif collection_id:
        where.append("collection_id = %(cid)s")
        params["cid"] = collection_id

    if ext:
        ext_norm = ext if ext.startswith(".") else f".{ext}"
        where.append("file_ext = %(ext)s")
        params["ext"] = ext_norm.lower()

    if q:
        where.append("(title ilike %(like)s or file_name ilike %(like)s or body_md ilike %(like)s)")
        params["like"] = f"%{q}%"

    clause = " and ".join(where)

    cur = await conn.execute(f"select count(*) as n from items where {clause}", params)
    total = (await cur.fetchone())["n"]

    params["limit"] = limit
    params["offset"] = offset
    cur = await conn.execute(
        f"""
        select {LIST_COLUMNS}
        from items
        where {clause}
        order by captured_at desc
        limit %(limit)s offset %(offset)s
        """,
        params,
    )
    return await cur.fetchall(), total


async def list_files_in_collections(
    conn: AsyncConnection, collection_ids: list[UUID], limit: int = 300
) -> list[dict]:
    """整合用：取若干分类（含子孙）下的全部文件轻量投影（含 analysis 摘要）。"""
    if not collection_ids:
        return []
    cur = await conn.execute(
        """
        select i.id, i.title, i.file_name, i.captured_at, i.analysis_version,
               i.body_hash, left(i.body_md, 400) as excerpt,
               coalesce(a.summary, '') as summary
        from items i
        left join lateral (
            select summary
            from item_analyses
            where item_id = i.id
            order by version desc
            limit 1
        ) a on true
        where i.deleted_at is null
          and i.kind = 'file'
          and i.collection_id = any(%(ids)s::uuid[])
        order by i.captured_at desc
        limit %(limit)s
        """,
        {"ids": [str(i) for i in collection_ids], "limit": limit},
    )
    return await cur.fetchall()


async def move_file(
    conn: AsyncConnection, item_id: UUID, collection_id: UUID | None
) -> bool:
    """移动文件到文件夹；`None` 表示挪回未分类。"""
    cur = await conn.execute(
        """
        update items set collection_id = %s, updated_at = now()
        where id = %s and kind = 'file' and deleted_at is null
        """,
        (None if collection_id is None else str(collection_id), str(item_id)),
    )
    return cur.rowcount > 0


# ------------------------- 导入状态（进度 / 吞吐）-------------------------


# 与 API 的旧记录兜底规则保持一致，筛选、计数与队列位置共用。
IMPORT_STAGE = """case when coalesce(ingest_stage, 'queued') = 'queued'
    and analysis_status in ('done', 'failed', 'skipped') then analysis_status
    else coalesce(ingest_stage, 'queued') end"""
IMPORT_STATUS = f"""case when ({IMPORT_STAGE}) in
    ('extract', 'normalize', 'analyze', 'embed', 'link') then 'running'
    when ({IMPORT_STAGE}) in ('done', 'failed', 'skipped') then ({IMPORT_STAGE})
    else 'queued' end"""


async def import_totals(conn: AsyncConnection) -> dict:
    cur = await conn.execute(f"""
        select status, count(*) as n, sum(progress) as progress_sum,
               min(captured_at) filter (where status = 'queued') as oldest_queued_at
        from (
            select ({IMPORT_STATUS}) as status, captured_at,
                   case when ({IMPORT_STATUS}) = 'done' then 100
                        else coalesce(ingest_progress, 0) end as progress
            from items where kind = 'file' and deleted_at is null
        ) imports group by status
    """)
    counts = {key: 0 for key in ('queued', 'running', 'done', 'failed', 'skipped')}
    progress_sum = 0
    oldest = None
    for row in await cur.fetchall():
        counts[row['status']] = int(row['n'])
        progress_sum += int(row['progress_sum'])
        if row['oldest_queued_at'] is not None:
            oldest = row['oldest_queued_at']
    return {**counts, 'total': sum(counts.values()),
            'progress_sum': progress_sum, 'oldest_queued_at': oldest}


async def list_import_rows(
    conn: AsyncConnection, limit: int = 60, *, offset: int = 0, status: str = 'all'
) -> list[dict]:
    """最近上传的文件及其入库进度投影。

    只取轻量列：`length(body_md)` 用于算吞吐基数，不把正文拉出来。
    """
    condition = ''
    params = {'limit': limit, 'offset': offset}
    if status == 'active':
        condition = f"and ({IMPORT_STATUS}) in ('queued', 'running')"
    elif status != 'all':
        condition = f'and ({IMPORT_STATUS}) = %(status)s'
        params['status'] = status
    cur = await conn.execute(
        f"""
        select id, title, file_name, file_ext, file_size, parse_error,
               analysis_status, ingest_stage, ingest_progress,
               ingest_started_at, ingest_finished_at, ingest_chars,
               ingest_attempts, captured_at, updated_at,
               length(coalesce(body_md, '')) as body_chars
        from items
        where kind = 'file' and deleted_at is null {condition}
        order by case when ({IMPORT_STATUS}) = 'running' then 0
                      when ({IMPORT_STATUS}) = 'queued' then 1 else 2 end,
                 captured_at desc, id desc
        limit %(limit)s offset %(offset)s
        """,
        params,
    )
    return await cur.fetchall()


async def queued_positions(conn: AsyncConnection) -> dict[str, int]:
    """排队中的文件各自的位置（1 = 队首），用于显示"前面还有 N 个"。"""
    cur = await conn.execute(
        f"""
        select id, row_number() over (order by captured_at asc, id asc) as pos
        from items
        where kind = 'file' and deleted_at is null
          and ({IMPORT_STATUS}) = 'queued'
        """
    )
    return {str(r["id"]): int(r["pos"]) for r in await cur.fetchall()}


async def recent_ingest_history(conn: AsyncConnection, limit: int = 30) -> list[dict]:
    """最近完成的任务，用来算"平均速度"和"预计剩余"。"""
    cur = await conn.execute(
        """
        select ingest_chars, ingest_started_at, ingest_finished_at
        from items
        where kind = 'file' and deleted_at is null
          and ingest_finished_at is not null
          and ingest_started_at is not null
          and ingest_chars > 0
        order by ingest_finished_at desc
        limit %(limit)s
        """,
        {"limit": limit},
    )
    return await cur.fetchall()


# ------------------------- 分类整合（综述缓存）-------------------------


async def get_collection_summary(conn: AsyncConnection, collection_id: UUID) -> dict | None:
    cur = await conn.execute(
        """
        select id, content_md, model, src_hash, created_at
        from collection_summaries
        where collection_id = %s
        """,
        (str(collection_id),),
    )
    return await cur.fetchone()


async def collection_files_hash(conn: AsyncConnection, collection_id: UUID) -> str:
    """当前该分类（含子孙）下文件集合的内容指纹，用于判断整合综述是否过期。"""
    import hashlib

    descendants = await descendant_ids(conn, collection_id)
    files = await list_files_in_collections(conn, descendants, limit=2000)
    h = hashlib.sha256()
    for f in sorted(files, key=lambda x: str(x["id"])):
        h.update(
            f"{f['id']}:{f.get('body_hash', '')}:{f.get('analysis_version', 0)}".encode()
        )
    return h.hexdigest()


async def save_collection_summary(
    conn: AsyncConnection,
    *,
    user_id: UUID,
    collection_id: UUID,
    content_md: str,
    model: str | None,
    src_hash: str,
) -> dict:
    """覆盖式保存某分类的整合综述（先删后插，分类维度唯一）。"""
    await conn.execute(
        "delete from collection_summaries where collection_id = %s",
        (str(collection_id),),
    )
    cur = await conn.execute(
        """
        insert into collection_summaries
            (user_id, collection_id, content_md, model, src_hash)
        values (%s, %s, %s, %s, %s)
        returning id, created_at
        """,
        (str(user_id), str(collection_id), content_md, model, src_hash),
    )
    return await cur.fetchone()


async def batch_move_files(
    conn: AsyncConnection, item_ids: list[UUID], collection_id: UUID | None
) -> list[UUID]:
    """批量移动文件到分类（None = 未分类）。

    只更新属于当前用户、未删除的文件；RLS 负责租户边界。
    返回真正被更新的 id，调用方据此算出失败项。
    """
    cur = await conn.execute(
        """
        update items
           set collection_id = %s, updated_at = now()
         where id = any(%s::uuid[])
           and kind = 'file' and deleted_at is null
        returning id
        """,
        (None if collection_id is None else str(collection_id), [str(i) for i in item_ids]),
    )
    return [r["id"] for r in await cur.fetchall()]


async def batch_delete_files(conn: AsyncConnection, item_ids: list[UUID]) -> list[UUID]:
    """批量软删除文件，语义与单条删除一致（保留原文便于事后找回）。"""
    cur = await conn.execute(
        """
        update items
           set deleted_at = now(), updated_at = now()
         where id = any(%s::uuid[])
           and kind = 'file' and deleted_at is null
        returning id
        """,
        ([str(i) for i in item_ids],),
    )
    return [r["id"] for r in await cur.fetchall()]


async def cancel_queued_ingest(
    conn: AsyncConnection, item_id: UUID, user_id: UUID
) -> str:
    """取消尚未被 worker 领取的解析任务。

    返回 `cancelled` / `running` / `none`。
    已开始的任务不强行打断：worker 没有安全的取消点，硬改状态会让分析结果
    与任务记录不一致，因此让用户等它跑完。
    """
    cur = await conn.execute(
        """
        select id, locked_at from jobs
         where kind = 'ingest' and finished_at is null
           and payload->>'itemId' = %s and payload->>'userId' = %s
         order by id desc limit 1
        """,
        (str(item_id), str(user_id)),
    )
    job = await cur.fetchone()
    if not job:
        return "none"
    if job["locked_at"] is not None:
        return "running"
    await conn.execute(
        """
        update jobs
           set finished_at = now(), locked_at = null,
               result = '{"cancelled": true}'::jsonb
         where id = %s
        """,
        (job["id"],),
    )
    return "cancelled"


async def mark_ingest_cancelled(conn: AsyncConnection, item_id: UUID) -> None:
    """把文件标记为「已跳过解析」，让导入面板不再显示为排队中。"""
    await conn.execute(
        """
        update items
           set ingest_stage = 'skipped', analysis_status = 'skipped',
               ingest_progress = 0, ingest_finished_at = now(), updated_at = now()
         where id = %s and deleted_at is null
        """,
        (str(item_id),),
    )
