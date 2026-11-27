"""用量与健康检查。"""

from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Depends

from app.api.deps import AuthUser, current_user, get_db
from app.config import settings
from app.infra.db import Database
from app.repo import infra as infra_repo
from app.repo import overview as overview_repo

router = APIRouter(tags=["stats"])


@router.get("/overview")
async def overview(
    auth: AuthUser = Depends(current_user),
    db: Database = Depends(get_db),
) -> dict:
    """首页一屏数据：计数 + 最近记录 + 今日待办数 + 最近一份总结。

    纯聚合读，不触发任何模型调用。
    """
    async with db.tx(auth.id) as conn:
        data = await overview_repo.overview(conn)

    return {
        "recordsTotal": data["recordsTotal"],
        "recordsWeek": data["recordsWeek"],
        "notesTotal": data["notesTotal"],
        "notesWeek": data["notesWeek"],
        "filesTotal": data["filesTotal"],
        "filesPending": data["filesPending"],
        "todosOpen": data["todosOpen"],
        "todosDue": data["todosDue"],
        "recent": [
            {
                "id": r["id"],
                "kind": r["kind"],
                "title": r["title"] or r.get("file_name"),
                "analysisStatus": r["analysis_status"],
                "capturedAt": r["captured_at"],
            }
            for r in data["recent"]
        ],
        "latestDigest": (
            {
                "id": data["latestDigest"]["id"],
                "kind": data["latestDigest"]["kind"],
                "periodStart": data["latestDigest"]["period_start"],
                "periodEnd": data["latestDigest"]["period_end"],
                "excerpt": data["latestDigest"]["excerpt"],
                "createdAt": data["latestDigest"]["created_at"],
            }
            if data["latestDigest"]
            else None
        ),
    }


@router.get("/stats/usage")
async def usage(
    auth: AuthUser = Depends(current_user),
    db: Database = Depends(get_db),
    month: str | None = None,
) -> dict:
    month = month or date.today().strftime("%Y-%m")
    async with db.tx(auth.id) as conn:
        rows = await infra_repo.usage_of_month(conn, auth.id, month)

    total_in = sum(r["tokens_in"] for r in rows)
    total_out = sum(r["tokens_out"] for r in rows)
    total_cached = sum(r["cached_tokens"] for r in rows)

    return {
        "month": month,
        "totalIn": total_in,
        "totalOut": total_out,
        "totalCached": total_cached,
        "quota": settings.daily_token_quota,
        "byPath": [
            {
                "day": r["day"],
                "path": r["path"],
                "model": r["model"],
                "tokensIn": r["tokens_in"],
                "tokensOut": r["tokens_out"],
                "cachedTokens": r["cached_tokens"],
                "calls": r["calls"],
            }
            for r in rows
        ],
    }
