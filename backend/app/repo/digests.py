"""阶段总结的数据访问，以及生成它需要的统计。

**所有数字都在这里算**，模型一个数字都不许写。
这是"总结里每个数字都可核对"能成立的唯一前提。
"""

from __future__ import annotations

import json
from datetime import UTC, date, datetime, timezone
from uuid import UUID

from psycopg import AsyncConnection


async def enqueue_digest(conn, *, user_id: UUID, kind: str, start: date, end: date,
                         request_key: str | None) -> int:
    from app.errors import InvalidInput
    from app.repo.infra import enqueue

    payload = {"userId": str(user_id), "kind": kind,
               "periodStart": start.isoformat(), "periodEnd": end.isoformat()}
    if request_key:
        # 同账号同请求串行化；唯一索引同时防止其它入口绕过锁。
        await conn.execute("select pg_advisory_xact_lock(hashtextextended(%s, 0))",
                           (f"digest:{user_id}:{request_key}",))
        cur = await conn.execute(
            "select id, payload from jobs where kind = 'digest' "
            "and payload->>'userId' = %s and payload->>'requestKey' = %s",
            (str(user_id), request_key),
        )
        existing = await cur.fetchone()
        if existing:
            if any(existing["payload"].get(k) != v for k, v in payload.items()):
                raise InvalidInput("同一请求标识不能用于不同回顾")
            return existing["id"]
        payload["requestKey"] = request_key
    return await enqueue(conn, kind="digest", payload=payload)


async def job_progress(conn, job_id: int, user_id: UUID) -> dict | None:
    cur = await conn.execute(
        "select id, kind, attempts, max_attempts, finished_at, last_error, result "
        "from jobs where id = %s and kind = 'digest' and payload->>'userId' = %s",
        (job_id, str(user_id)),
    )
    return await cur.fetchone()


async def digest_for_job(conn, job_id: int) -> UUID | None:
    cur = await conn.execute("select id from digests where source_job_id = %s", (job_id,))
    row = await cur.fetchone()
    return row["id"] if row else None


async def collect_stats(conn: AsyncConnection, start: date, end: date) -> dict:
    """一份总结所需的全部原始数字。

    每一项都能被 `verify.py` 拿去和正文里的占位符对齐，
    也都能被人工复核——这是"可验证"的具体含义。
    """
    cur = await conn.execute(
        """
        select
            count(*)::int                                                  as item_count,
            count(*) filter (where kind = 'idea')::int                      as idea_count,
            count(*) filter (where kind = 'todo')::int                      as todo_note_count,
            count(distinct date_trunc('day', captured_at))::int            as active_days
        from items
        where user_id = current_user_id()
          and deleted_at is null
          and captured_at >= %(start)s::date
          and captured_at < (%(end)s::date + 1)
        """,
        {"start": start, "end": end},
    )
    base = await cur.fetchone()

    cur = await conn.execute(
        """
        select tag, count(*)::int as n
        from items, unnest(tags) as tag
        where user_id = current_user_id()
          and deleted_at is null
          and captured_at >= %(start)s::date
          and captured_at < (%(end)s::date + 1)
        group by tag
        order by n desc, tag
        limit 8
        """,
        {"start": start, "end": end},
    )
    topics = await cur.fetchall()

    cur = await conn.execute(
        """
        select
            count(*)::int                                          as todo_total,
            count(*) filter (where status = 'done')::int            as todo_done,
            count(*) filter (where status = 'open')::int            as todo_open,
            count(*) filter (where status = 'open' and due_date < current_date)::int as todo_overdue
        from todos
        where user_id = current_user_id()
          and created_at >= %(start)s::date
          and created_at < (%(end)s::date + 1)
        """,
        {"start": start, "end": end},
    )
    todos = await cur.fetchone()

    cur = await conn.execute(
        """
        select count(*)::int as n
        from item_links l
        join items i on i.id = l.src_item_id
        where l.user_id = current_user_id()
          and i.deleted_at is null
          and l.created_at >= %(start)s::date
          and l.created_at < (%(end)s::date + 1)
        """,
        {"start": start, "end": end},
    )
    link_count = (await cur.fetchone())["n"]

    top_titles = await top_items(conn, start, end, limit=12)

    return {
        "itemCount": base["item_count"],
        "ideaCount": base["idea_count"],
        "activeDays": base["active_days"],
        "topTopics": [t["tag"] for t in topics],
        "topicCounts": {t["tag"]: t["n"] for t in topics},
        "todoTotal": todos["todo_total"],
        "todoDone": todos["todo_done"],
        "todoOpen": todos["todo_open"],
        "todoOverdue": todos["todo_overdue"],
        "linkCount": link_count,
        "topItems": top_titles,
    }


async def top_items(
    conn: AsyncConnection, start: date, end: date, limit: int = 12
) -> list[dict]:
    """该时段内"信息量最大"的记录，作为总结的叙述素材。

    排序依据是关联数 + 正文长度：被关联多的通常更重要，长文通常更有内容。
    这两个都是可解释的，不用模型判断重要性。
    """
    cur = await conn.execute(
        """
        select i.id, i.title, i.kind, i.analysis_version,
               left(i.body_md, 400) as excerpt,
               length(i.body_md) as body_len,
               (select count(*) from item_links l where l.src_item_id = i.id
                 or l.dst_item_id = i.id) as link_count
        from items i
        where i.user_id = current_user_id()
          and i.deleted_at is null
          and i.captured_at >= %(start)s::date
          and i.captured_at < (%(end)s::date + 1)
        order by link_count desc, body_len desc
        limit %(limit)s
        """,
        {"start": start, "end": end, "limit": limit},
    )
    return await cur.fetchall()


async def insert_digest(
    conn: AsyncConnection,
    *,
    user_id: UUID,
    kind: str,
    period_start: date,
    period_end: date,
    content_md: str,
    stats: dict,
    action_items: list[dict],
    model: str | None,
    prompt_version: str,
    evidence: list[dict],
    source_job_id: int | None = None,
) -> UUID:
    """写总结 + 证据快照，同一事务。

    证据里存 `item_version`（当时的 analysis_version）。
    结论只对生成它的那个版本负责：记录后来被重新分析，总结会被触发器标记为过期。
    """
    if source_job_id is not None:
        await conn.execute("select pg_advisory_xact_lock(%s)", (source_job_id,))
        existing = await digest_for_job(conn, source_job_id)
        if existing:
            return existing
    cur = await conn.execute(
        """
        insert into digests (user_id, kind, period_start, period_end, content_md,
                             stats, action_items, model, prompt_version, source_job_id)
        values (%s, %s, %s, %s, %s, %s::jsonb, %s::jsonb, %s, %s, %s)
        on conflict (source_job_id) do update set source_job_id = excluded.source_job_id
        returning id
        """,
        (
            str(user_id),
            kind,
            period_start,
            period_end,
            content_md,
            json.dumps(stats, ensure_ascii=False, default=str),
            json.dumps(action_items, ensure_ascii=False, default=str),
            model,
            prompt_version,
            source_job_id,
        ),
    )
    digest_id = (await cur.fetchone())["id"]

    if evidence:
        rows = [
            (str(digest_id), str(e["item_id"]), int(e["item_version"]), e.get("quote"))
            for e in evidence
        ]
        async with conn.cursor() as c:
            await c.executemany(
                """
                insert into digest_evidence (digest_id, item_id, item_version, quote)
                values (%s, %s, %s, %s)
                on conflict (digest_id, item_id) do nothing
                """,
                rows,
            )
    return digest_id


async def get_digest(conn: AsyncConnection, digest_id: UUID) -> dict | None:
    cur = await conn.execute(
        """
        select id, kind, period_start, period_end, content_md, stats,
               action_items, adopted_actions, stale, model, created_at
        from digests where id = %s
        """,
        (str(digest_id),),
    )
    return await cur.fetchone()


async def adopt_action(
    conn: AsyncConnection, digest_id: UUID, index: int, todo_id: UUID
) -> dict | None:
    """记录「某条建议已加入待办」。

    返回最终采纳项；摘要不存在或序号越界返回 None。
    同一序号重复提交只保留第一次的 todo，避免同一条建议生成多个待办后
    状态来回跳。
    """
    cur = await conn.execute(
        "select action_items, adopted_actions from digests where id = %s for update",
        (str(digest_id),),
    )
    row = await cur.fetchone()
    if not row:
        return None
    items = row.get("action_items") or []
    if not isinstance(items, list) or index < 0 or index >= len(items):
        return None
    adopted = row.get("adopted_actions") or []
    if not isinstance(adopted, list):
        adopted = []
    existing = next(
        (a for a in adopted if isinstance(a, dict) and a.get("index") == index), None
    )
    if existing:
        return existing
    entry = {
        "index": index,
        "todoId": str(todo_id),
        "adoptedAt": datetime.now(UTC).isoformat(),
    }
    await conn.execute(
        "update digests set adopted_actions = %s::jsonb where id = %s",
        (json.dumps([*adopted, entry], ensure_ascii=False), str(digest_id)),
    )
    return entry


async def action_states(conn: AsyncConnection, rows: list[dict]) -> dict[str, list[dict]]:
    """把采纳记录补上待办当前状态，按 digest id 分组返回。

    一次查询覆盖整页，避免每条摘要各查一次。
    """
    todo_ids = {
        str(a.get("todoId"))
        for row in rows
        for a in (row.get("adopted_actions") or [])
        if isinstance(a, dict) and a.get("todoId")
    }
    statuses: dict[str, dict] = {}
    if todo_ids:
        cur = await conn.execute(
            "select id, status, text from todos where id = any(%s::uuid[])",
            (list(todo_ids),),
        )
        statuses = {str(r["id"]): r for r in await cur.fetchall()}

    out: dict[str, list[dict]] = {}
    for row in rows:
        states = []
        for a in row.get("adopted_actions") or []:
            if not isinstance(a, dict):
                continue
            todo = statuses.get(str(a.get("todoId")))
            states.append(
                {
                    "index": a.get("index"),
                    "todoId": a.get("todoId"),
                    "adoptedAt": a.get("adoptedAt"),
                    # 待办被删掉时为 None，前端据此提示「关联待办已删除」
                    "todoStatus": todo["status"] if todo else None,
                    "todoText": todo["text"] if todo else None,
                }
            )
        out[str(row["id"])] = states
    return out


async def digest_evidence(conn: AsyncConnection, digest_ids: list[UUID]) -> dict[str, list[dict]]:
    """证据快照 + 当前记录标题，供「这条建议依据什么」展示。"""
    if not digest_ids:
        return {}
    cur = await conn.execute(
        """
        select e.digest_id, e.item_id, e.item_version, e.quote,
               coalesce(i.title, i.file_name) as title, i.kind,
               i.analysis_version as current_version
        from digest_evidence e
        left join items i on i.id = e.item_id and i.deleted_at is null
        where e.digest_id = any(%s::uuid[])
        order by e.digest_id, e.item_id
        """,
        ([str(d) for d in digest_ids],),
    )
    out: dict[str, list[dict]] = {}
    for r in await cur.fetchall():
        out.setdefault(str(r["digest_id"]), []).append(
            {
                "itemId": str(r["item_id"]),
                "title": r.get("title") or "已删除的记录",
                "kind": r.get("kind"),
                "quote": r.get("quote"),
                "itemVersion": r.get("item_version"),
                "currentVersion": r.get("current_version"),
                "missing": r.get("title") is None and r.get("kind") is None,
            }
        )
    return out



async def list_digests(conn: AsyncConnection, limit: int = 20, offset: int = 0) -> list[dict]:
    cur = await conn.execute(
        """
        select id, kind, period_start, period_end, stale, created_at,
               left(content_md, 200) as preview
        from digests
        where user_id = current_user_id()
        order by created_at desc, id desc
        limit %s offset %s
        """,
        (limit, offset),
    )
    return await cur.fetchall()


async def evidence_versions(conn: AsyncConnection, digest_id: UUID) -> list[dict]:
    cur = await conn.execute(
        """
        select e.item_id, e.item_version, i.analysis_version as current_version, i.title
        from digest_evidence e
        join items i on i.id = e.item_id
        where e.digest_id = %s
        """,
        (str(digest_id),),
    )
    return await cur.fetchall()
