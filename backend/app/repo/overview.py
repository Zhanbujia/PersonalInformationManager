"""「今日」首页需要的一屏数据。

首页是纯读聚合：所有数字都在 SQL 里算，不调模型，
所以刷新首页既不会花钱，也不会因为模型抖动而变慢。
"""

from __future__ import annotations

from psycopg import AsyncConnection


async def overview(conn: AsyncConnection, *, recent_limit: int = 6) -> dict:
    """一次事务里取齐：计数、最近记录、今日待办、最近一份总结。

    所有查询都靠 RLS 限定租户，不手写 user_id 条件。
    """
    cur = await conn.execute(
        """
        select
            count(*)::int                                                    as records_total,
            count(*) filter (where captured_at >= date_trunc('week', now()))::int
                                                                             as records_week,
            -- 笔记徽记/首页统计只算文字记录；文件在资料库单独计数，避免两处口径打架
            count(*) filter (where kind <> 'file')::int                       as notes_total,
            count(*) filter (where kind <> 'file'
                              and captured_at >= date_trunc('week', now()))::int
                                                                             as notes_week,
            count(*) filter (where kind = 'file')::int                        as files_total,
            count(*) filter (where kind = 'file'
                              and analysis_status in ('pending', 'running'))::int
                                                                             as files_pending
        from items
        where deleted_at is null
        """
    )
    items = await cur.fetchone() or {}

    cur = await conn.execute(
        """
        select
            count(*) filter (where status = 'open')::int                        as todos_open,
            count(*) filter (where status = 'open'
                              and due_date is not null
                              and due_date <= current_date)::int                as todos_due
        from todos
        """
    )
    todos = await cur.fetchone() or {}

    cur = await conn.execute(
        """
        select id, kind, title, analysis_status, captured_at,
               case when kind = 'file' then file_name else null end as file_name
        from items
        where deleted_at is null
        order by captured_at desc
        limit %s
        """,
        (recent_limit,),
    )
    recent = await cur.fetchall()

    cur = await conn.execute(
        """
        select id, kind, period_start, period_end, left(content_md, 320) as excerpt, created_at
        from digests
        order by created_at desc
        limit 1
        """
    )
    digest = await cur.fetchone()

    return {
        "recordsTotal": int(items.get("records_total") or 0),
        "recordsWeek": int(items.get("records_week") or 0),
        "notesTotal": int(items.get("notes_total") or 0),
        "notesWeek": int(items.get("notes_week") or 0),
        "filesTotal": int(items.get("files_total") or 0),
        "filesPending": int(items.get("files_pending") or 0),
        "todosOpen": int(todos.get("todos_open") or 0),
        "todosDue": int(todos.get("todos_due") or 0),
        "recent": recent,
        "latestDigest": digest,
    }
