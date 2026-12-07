"""记录、分析结果、切片、关联的数据访问。

所有函数都接收一个已经 `SET LOCAL app.user_id` 的连接，
也就是说：**这里的 SQL 不需要再写 `where user_id = ?`**（除了分页列表这类要排序的），
RLS 会兜住。写显式条件是为了让索引能用上，不是为了安全。
"""

from __future__ import annotations

import hashlib
import json
from typing import Any
from uuid import UUID

from psycopg import AsyncConnection


# --------------------------------------------------------------------------- items


async def create_item(
    conn: AsyncConnection,
    *,
    user_id: UUID,
    kind: str,
    raw_input: str,
    body_md: str,
    content_hash: str,
    search_text: str,
    source_channel: str,
    source_url: str | None,
    title: str | None,
    title_pinned: bool = False,
    file_name: str | None = None,
    mime_type: str | None = None,
    file_size: int | None = None,
    file_ext: str | None = None,
    storage_key: str | None = None,
    collection_id: str | None = None,
) -> tuple[dict | None, dict | None]:
    """插入记录。返回 (新记录, 重复的已有记录)——两者必有其一。

    去重靠 `unique(user_id, content_hash)`。`on conflict do nothing` 时拿不到
    returning，所以再查一次已有行，把"重复"这件事如实告诉用户，
    而不是静默丢弃或报 500。

    文件类记录的 `content_hash` 是**文件字节的 sha256**（不是正文哈希）：
    上传时正文还没抽出来，而且这样天然做到"同一个文件传两次算重复"。
    """
    cur = await conn.execute(
        """
        insert into items (user_id, kind, raw_input, body_md, content_hash, body_hash,
                           search_text, source_channel, source_url, title, title_pinned,
                           file_name, mime_type, file_size, file_ext, storage_key,
                           collection_id)
        values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
        on conflict (user_id, content_hash) do nothing
        returning id, analysis_status, captured_at
        """,
        (
            str(user_id),
            kind,
            raw_input,
            body_md,
            content_hash,
            hashlib.sha256(body_md.encode("utf-8")).hexdigest(),
            search_text,
            source_channel,
            source_url,
            title,
            title_pinned,
            file_name,
            mime_type,
            file_size,
            file_ext,
            storage_key,
            collection_id,
        ),
    )
    row = await cur.fetchone()
    if row:
        return row, None

    cur = await conn.execute(
        """
        select id, analysis_status, captured_at from items
        where user_id = %s and content_hash = %s
        """,
        (str(user_id), content_hash),
    )
    return None, await cur.fetchone()


async def get_item(
    conn: AsyncConnection, item_id: UUID, *, with_analysis: bool = True, for_update: bool = False
) -> dict | None:
    cur = await conn.execute(
        """
        select id, kind, title, body_md, raw_input, source_channel, source_url, tags,
               content_hash, body_hash, captured_at, updated_at, analysis_status, analysis_version, content_version,
               embedding_status, user_pinned, file_name, mime_type, file_size, file_ext,
               parse_error, collection_id
        from items
        where id = %s and deleted_at is null
        """ + (" for update" if for_update else ""),
        (str(item_id),),
    )
    item = await cur.fetchone()
    if not item:
        return None
    if with_analysis:
        item["analysis"] = await latest_analysis(
            conn, item_id, source_hash=item["body_hash"]
        )
    return item


_ITEM_LIST_COLUMNS = """
    i.id, i.kind, i.title, i.body_md, i.raw_input, i.source_channel, i.source_url, i.tags,
    i.content_hash, i.body_hash, i.captured_at, i.updated_at, i.analysis_status,
    i.analysis_version, i.content_version, i.embedding_status, i.user_pinned, i.file_name, i.mime_type,
    i.file_size, i.file_ext, i.parse_error, i.collection_id,
    a.summary as a_summary, a.key_points as a_key_points,
    a.todos_extracted as a_todos_extracted, a.confidence as a_confidence,
    a.model as a_model, a.version as a_version, a.created_at as a_created_at
"""


async def list_items(
    conn: AsyncConnection,
    *,
    limit: int,
    offset: int,
    kind: str | None = None,
    exclude_kind: str | None = None,
    tag: str | None = None,
    q: str | None = None,
    status: str | None = None,
) -> tuple[list[dict], int]:
    """列表 + 总数。搜索走 `items.search_text` 的 gin 索引（jieba 分词后写入）。

    `exclude_kind` 给「笔记」页用：文件归资料库，不混进文字记录列表。
    """
    where = ["deleted_at is null"]
    params: dict[str, Any] = {}

    if kind:
        where.append("kind = %(kind)s")
        params["kind"] = kind
    if exclude_kind:
        where.append("kind <> %(exclude_kind)s")
        params["exclude_kind"] = exclude_kind
    if tag:
        where.append("%(tag)s = any(tags)")
        params["tag"] = tag
    if status:
        where.append("analysis_status = %(status)s")
        params["status"] = status
    if q:
        # 注意：这里用 websearch_to_tsquery 之前的 plainto_tsquery 更稳，
        # 但 search_text 已分词，plainto 足够；再用 trgm 兜一层模糊匹配
        where.append(
            "(to_tsvector('simple', search_text) @@ plainto_tsquery('simple', %(q)s)"
            " or body_md ilike %(like)s)"
        )
        params["q"] = q
        params["like"] = f"%{q}%"

    clause = " and ".join(where)
    cur = await conn.execute(f"select count(*) as n from items where {clause}", params)
    total = (await cur.fetchone())["n"]

    params["limit"] = limit
    params["offset"] = offset
    cur = await conn.execute(
        f"""
        select {_ITEM_LIST_COLUMNS}
        from items i
        left join lateral (
            select summary, key_points, todos_extracted, confidence, model, version, created_at
            from item_analyses
            where item_id = i.id and source_hash = i.body_hash
            order by version desc
            limit 1
        ) a on true
        where {clause}
        order by i.captured_at desc
        limit %(limit)s offset %(offset)s
        """,
        params,
    )
    rows = await cur.fetchall()
    for row in rows:
        # 列表页之前没带 analysis，前端只能拿 bodyMd 前 110 字当摘要，
        # 展开后再显示完整 bodyMd，就成了"两段几乎一样的内容"。
        fields = {
            key: row.pop(f"a_{key}", None)
            for key in ("summary", "key_points", "todos_extracted", "confidence", "model", "version", "created_at")
        }
        if fields["summary"] is None and fields["version"] is None:
            row["analysis"] = None
            continue
        fields["summary"] = fields["summary"] or ""
        fields["key_points"] = fields["key_points"] or []
        fields["todos_extracted"] = fields["todos_extracted"] or []
        row["analysis"] = fields
    return rows, total


async def patch_item(
    conn: AsyncConnection,
    item_id: UUID,
    *,
    title: str | None,
    body_md: str | None,
    kind: str | None,
    tags: list[str] | None,
    body_search_text: str | None = None,
    body_hash: str | None = None,
    content_version: int | None = None,
) -> dict | None:
    """更新用户可编辑字段。

    只有标题、类型或标签被手工修改时才锁定模型元数据；正文变化会使分析、
    向量和关联失效，由 API 在同一事务内投递新的 ingest 任务。
    """
    sets = ["updated_at = now()", "content_version = content_version + 1"]
    params: dict[str, Any] = {"id": str(item_id), "content_version": content_version}
    pin_user = False

    if title is not None:
        sets.extend(["title = %(title)s", "title_pinned = true"])
        pin_user = True
        params["title"] = title
    if body_md is not None:
        sets.extend(
            [
                "body_md = %(body)s",
                "content_hash = %(hash)s",
                "body_hash = %(hash)s",
                "search_text = %(stext)s",
                "analysis_status = case when body_md is distinct from %(body)s then 'pending' else analysis_status end",
                "embedding_status = case when body_md is distinct from %(body)s then 'pending' else embedding_status end",
                "parse_error = case when body_md is distinct from %(body)s then null else parse_error end",
            ]
        )
        params["body"] = body_md
        params["hash"] = body_hash or ""
        params["stext"] = body_search_text or ""
    if kind is not None:
        sets.append("kind = %(kind)s")
        pin_user = True
        params["kind"] = kind
    if tags is not None:
        sets.append("tags = %(tags)s")
        pin_user = True
        params["tags"] = tags
    if pin_user:
        # title/kind/tags 同一次 patch 只能写一次；PostgreSQL 不接受重复赋值同一列
        sets.append("user_pinned = true")

    cur = await conn.execute(
        f"""
        update items set {", ".join(sets)}
        where id = %(id)s and deleted_at is null
          and (%(content_version)s::bigint is null or content_version = %(content_version)s)
        returning id
        """,
        params,
    )
    row = await cur.fetchone()
    if not row:
        return None
    return await get_item(conn, item_id)


async def soft_delete_item(conn: AsyncConnection, item_id: UUID) -> bool:
    cur = await conn.execute(
        "update items set deleted_at = now() where id = %s and deleted_at is null",
        (str(item_id),),
    )
    return cur.rowcount > 0


async def set_analysis_status(
    conn: AsyncConnection, item_id: UUID, status: str
) -> int:
    cur = await conn.execute(
        "update items set analysis_status = %s, updated_at = now() where id = %s",
        (status, str(item_id)),
    )
    return cur.rowcount


async def get_item_for_worker(conn: AsyncConnection, item_id: UUID) -> dict | None:
    """worker 取原文用：只要还没被删，什么状态都拿。

    文件类记录还要带 `storage_key` / `file_ext`，流水线据此判断"正文为空时先抽文件"。
    """
    cur = await conn.execute(
        "select id, body_md, raw_input, content_hash, body_hash, kind, source_url, "
        "analysis_version, embedding_status, user_pinned, storage_key, file_ext, "
        "file_name, mime_type, parse_error "
        "from items where id = %s and deleted_at is null",
        (str(item_id),),
    )
    return await cur.fetchone()


async def set_extracted_text(
    conn: AsyncConnection,
    item_id: UUID,
    *,
    body_md: str,
    raw_input: str,
    search_text: str,
) -> int:
    """把从文件抽出的正文写回主表。**不动 content_hash**：文件记录的哈希是文件字节哈希，
    改了会破坏"同一文件重复上传"的去重语义。

    写库前再兜一层 NUL 清理：抽取层已经清过，但正文也可能来自用户粘贴/第三方解析器，
    让数据库报 DataError 不如在这里就地修好。
    """
    body_md = body_md.replace("\x00", "") if "\x00" in body_md else body_md
    raw_input = raw_input.replace("\x00", "") if "\x00" in raw_input else raw_input
    search_text = search_text.replace("\x00", "") if "\x00" in search_text else search_text
    cur = await conn.execute(
        """
        update items
           set body_md = %s, raw_input = %s, search_text = %s, body_hash = %s,
               parse_error = null, updated_at = now()
         where id = %s and deleted_at is null
        """,
        (
            body_md,
            raw_input,
            search_text,
            hashlib.sha256(body_md.encode("utf-8")).hexdigest(),
            str(item_id),
        ),
    )
    return cur.rowcount


async def set_parse_error(
    conn: AsyncConnection, item_id: UUID, *, status: str, error: str | None
) -> int:
    cur = await conn.execute(
        """
        update items
           set analysis_status = %s, parse_error = %s, updated_at = now()
         where id = %s and deleted_at is null
        """,
        (status, (error or "")[:500] or None, str(item_id)),
    )
    return cur.rowcount


# ------------------------------------------------------------------- ingest 进度
#
# 进度是**阶段级**的：每一步内部（解析器调用、模型调用）没法细分，
# 所以这里只在阶段切换时跳变。权重是写死的，前端据此显示"第 N/4 步"。
# 这些值同时被 /library/imports 用于算整体进度，改动时要一起改前端文案。

INGEST_STAGES = ("queued", "extract", "normalize", "analyze", "embed", "link",
                 "done", "failed", "skipped")

STAGE_PROGRESS = {
    "queued": 0,
    "extract": 10,
    "normalize": 35,
    "analyze": 40,
    "embed": 85,
    "link": 95,
    "done": 100,
    "failed": 100,
    "skipped": 100,
}


async def start_ingest(
    conn: AsyncConnection,
    item_id: UUID,
    *,
    stage: str = "extract",
    chars: int = 0,
) -> int:
    """worker 真正开始处理时调用：记开始时间、累加尝试次数。

    `ingest_started_at` 用 coalesce 保留第一次开始的时间——
    重试时不该把"已等待多久"清零，否则耗时统计会骗人。
    """
    cur = await conn.execute(
        """
        update items
           set ingest_stage = %s,
               ingest_progress = %s,
               ingest_started_at = coalesce(ingest_started_at, now()),
               ingest_finished_at = null,
               ingest_attempts = ingest_attempts + 1,
               ingest_chars = greatest(ingest_chars, %s),
               updated_at = now()
         where id = %s and deleted_at is null
        """,
        (stage, STAGE_PROGRESS.get(stage, 0), max(0, chars), str(item_id)),
    )
    return cur.rowcount


async def advance_ingest(
    conn: AsyncConnection,
    item_id: UUID,
    *,
    stage: str,
    chars: int | None = None,
) -> int:
    """推进到下一个阶段。`chars` 传已处理的正文字符数（算吞吐用）。"""
    cur = await conn.execute(
        """
        update items
           set ingest_stage = %s,
               ingest_progress = %s,
               ingest_chars = case when %s::int is null then ingest_chars
                                   else greatest(ingest_chars, %s::int) end,
               updated_at = now()
         where id = %s and deleted_at is null
        """,
        (
            stage,
            STAGE_PROGRESS.get(stage, 0),
            chars,
            chars,
            str(item_id),
        ),
    )
    return cur.rowcount


async def finish_ingest(
    conn: AsyncConnection,
    item_id: UUID,
    *,
    stage: str,
    chars: int | None = None,
) -> int:
    """收尾：写终态与结束时间（done / failed / skipped）。"""
    cur = await conn.execute(
        """
        update items
           set ingest_stage = %s,
               ingest_progress = %s,
               ingest_finished_at = now(),
               ingest_chars = case when %s::int is null then ingest_chars
                                   else greatest(ingest_chars, %s::int) end,
               updated_at = now()
         where id = %s and deleted_at is null
        """,
        (stage, STAGE_PROGRESS.get(stage, 100), chars, chars, str(item_id)),
    )
    return cur.rowcount


async def reset_ingest(conn: AsyncConnection, item_id: UUID) -> int:
    """重新入队（重新分析 / 正文变更）：清掉上一轮的耗时，进度归零。"""
    cur = await conn.execute(
        """
        update items
           set ingest_stage = 'queued',
               ingest_progress = 0,
               ingest_started_at = null,
               ingest_finished_at = null,
               ingest_chars = 0,
               updated_at = now()
         where id = %s and deleted_at is null
        """,
        (str(item_id),),
    )
    return cur.rowcount



async def get_file_meta(conn: AsyncConnection, item_id: UUID) -> dict | None:
    cur = await conn.execute(
        "select id, storage_key, file_name, mime_type, file_size, file_ext "
        "from items where id = %s and deleted_at is null",
        (str(item_id),),
    )
    return await cur.fetchone()


# --------------------------------------------------------------------------- analyses


async def latest_analysis(
    conn: AsyncConnection, item_id: UUID, *, source_hash: str | None = None
) -> dict | None:
    params: list[str] = [str(item_id)]
    source_clause = ""
    if source_hash is not None:
        source_clause = "and source_hash = %s"
        params.append(source_hash)
    cur = await conn.execute(
        f"""
        select summary, key_points, todos_extracted, confidence, model, version,
               source_hash, created_at
        from item_analyses
        where item_id = %s {source_clause}
        order by version desc
        limit 1
        """,
        params,
    )
    return await cur.fetchone()


async def next_analysis_version(conn: AsyncConnection, item_id: UUID) -> int:
    cur = await conn.execute(
        "select coalesce(max(version), 0) + 1 as v from item_analyses where item_id = %s",
        (str(item_id),),
    )
    return (await cur.fetchone())["v"]


async def insert_analysis(
    conn: AsyncConnection,
    *,
    item_id: UUID,
    version: int,
    summary: str,
    key_points: list[dict],
    todos_extracted: list[dict],
    confidence: float,
    model: str,
    prompt_version: str,
    raw_json: dict,
    source_hash: str,
) -> None:
    await conn.execute(
        """
        insert into item_analyses
            (item_id, version, summary, key_points, todos_extracted,
             confidence, model, prompt_version, raw_json, source_hash)
        values (%s, %s, %s, %s::jsonb, %s::jsonb, %s, %s, %s, %s::jsonb, %s)
        """,
        (
            str(item_id),
            version,
            summary,
            json.dumps(key_points, ensure_ascii=False),
            json.dumps(todos_extracted, ensure_ascii=False),
            confidence,
            model,
            prompt_version,
            json.dumps(raw_json, ensure_ascii=False, default=str),
            source_hash,
        ),
    )


# --------------------------------------------------------------------------- chunks


async def replace_chunks(
    conn: AsyncConnection,
    *,
    item_id: UUID,
    user_id: UUID,
    chunks: list[dict],
    model: str | None,
) -> int:
    """整体替换某条记录的切片。

    先删后插，放在同一事务里：重跑流水线不会留下孤儿切片。
    这也是幂等的一部分——重算两次结果一样。
    """
    await conn.execute("delete from chunks where item_id = %s", (str(item_id),))
    if not chunks:
        return 0

    rows = []
    for idx, c in enumerate(chunks):
        emb = c.get("embedding")
        rows.append(
            (
                str(item_id),
                str(user_id),
                idx,
                c["text"],
                c.get("search_text", ""),
                c["start"],
                c["end"],
                None if emb is None else "[" + ",".join(f"{x:.6f}" for x in emb) + "]",
                model,
            )
        )

    async with conn.cursor() as cur:
        await cur.executemany(
            """
            insert into chunks (item_id, user_id, idx, text, search_text,
                                start_off, end_off, embedding, model)
            values (%s, %s, %s, %s, %s, %s, %s, %s::vector, %s)
            """,
            rows,
        )
    return len(rows)


async def list_chunks(conn: AsyncConnection, item_id: UUID) -> list[dict]:
    cur = await conn.execute(
        "select idx, text, start_off, end_off from chunks where item_id = %s order by idx",
        (str(item_id),),
    )
    return await cur.fetchall()


async def set_embedding_status(
    conn: AsyncConnection, item_id: UUID, status: str
) -> int:
    cur = await conn.execute(
        "update items set embedding_status = %s, updated_at = now() where id = %s",
        (status, str(item_id)),
    )
    return cur.rowcount


async def chunks_without_vectors(conn: AsyncConnection, item_id: UUID) -> int:
    cur = await conn.execute(
        "select count(*) as n from chunks where item_id = %s and embedding is null",
        (str(item_id),),
    )
    return (await cur.fetchone())["n"]


# --------------------------------------------------------------------------- links


async def upsert_links(
    conn: AsyncConnection, *, user_id: UUID, src_item_id: UUID, links: list[dict]
) -> int:
    if not links:
        return 0
    rows = [
        (
            str(user_id),
            str(src_item_id),
            str(link["item_id"]),
            link.get("relation", "similar"),
            float(link["score"]),
            link.get("reason"),
        )
        for link in links
    ]
    async with conn.cursor() as cur:
        await cur.executemany(
            """
            insert into item_links (user_id, src_item_id, dst_item_id, relation, score, reason)
            values (%s, %s, %s, %s, %s, %s)
            on conflict (src_item_id, dst_item_id)
            do update set score = excluded.score, relation = excluded.relation,
                          reason = coalesce(excluded.reason, item_links.reason)
            """,
            rows,
        )
    return len(rows)


async def get_links(conn: AsyncConnection, item_id: UUID, limit: int = 10) -> list[dict]:
    """出链与入链都算关联：A 关联到 B，从 B 也应该看得到 A。"""
    cur = await conn.execute(
        """
        select i.id as item_id, i.title, l.relation, l.score, l.reason
        from item_links l
        join items i on i.id = l.dst_item_id
        where l.src_item_id = %(id)s and i.deleted_at is null
        union
        select i.id as item_id, i.title, l.relation, l.score, l.reason
        from item_links l
        join items i on i.id = l.src_item_id
        where l.dst_item_id = %(id)s and i.deleted_at is null
        order by score desc
        limit %(limit)s
        """,
        {"id": str(item_id), "limit": limit},
    )
    return await cur.fetchall()


async def delete_outgoing_links(conn: AsyncConnection, item_id: UUID) -> int:
    cur = await conn.execute("delete from item_links where src_item_id = %s", (str(item_id),))
    return cur.rowcount
