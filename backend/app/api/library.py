"""资料库接口：文件夹 + 文件列表。

文件本身仍走 `/items` 的上传 / 详情 / 下载 / 删除，这里只补两件事：
文件夹的增删改查，以及按文件夹/关键词/类型筛选文件列表。
"""

from __future__ import annotations

import statistics
from datetime import UTC, datetime, timezone
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from pydantic import Field

from app.agents.consolidate import ConsolidateContext, consolidate_collection
from app.api.deps import AuthUser, current_user, get_db, get_models, get_worker_db
from app.errors import AppError, DuplicateContent, InvalidInput, NotFound
from app.infra.db import Database
from app.infra.llm import Models
from app.repo import library as library_repo
from app.schemas.models import ApiModel

router = APIRouter(prefix="/library", tags=["library"])

# 入库流水线对外暴露的四个步骤。`normalize` 并入抽取阶段：
# 用户视角"读文件"就是一步，没必要把规范化单列成一个进度。
ACTIVE_STAGES = {"extract", "normalize", "analyze", "embed", "link"}

STAGE_LABELS = {
    "queued": "排队中",
    "extract": "抽取正文",
    "normalize": "整理文本",
    "analyze": "AI 分析",
    "embed": "向量化",
    "link": "建关联",
    "done": "已完成",
    "failed": "失败",
    "skipped": "已跳过",
}

STAGE_STEPS: dict[str, tuple[int, int, str]] = {
    "queued": (1, 4, "抽取文本"),
    "extract": (1, 4, "抽取文本"),
    "normalize": (1, 4, "抽取文本"),
    "analyze": (2, 4, "AI 分析"),
    "embed": (3, 4, "向量化"),
    "link": (4, 4, "建关联"),
    "done": (4, 4, "已完成"),
    "failed": (1, 4, "已中断"),
    "skipped": (1, 4, "已跳过"),
}


class CollectionIn(ApiModel):
    name: str = Field(min_length=1, max_length=80)
    parentId: UUID | None = None


class MoveIn(ApiModel):
    collection_id: UUID | None = None


def _file_out(r: dict) -> dict:
    return {
        "id": r["id"],
        "title": r.get("title"),
        "fileName": r.get("file_name"),
        "mimeType": r.get("mime_type"),
        "fileSize": r.get("file_size"),
        "fileExt": r.get("file_ext"),
        "parseError": r.get("parse_error"),
        "analysisStatus": r["analysis_status"],
        "analysisVersion": r["analysis_version"],
        "ingestStage": r.get("ingest_stage"),
        "ingestProgress": r.get("ingest_progress"),
        "collectionId": r.get("collection_id"),
        "capturedAt": r["captured_at"],
        "updatedAt": r["updated_at"],
        "excerpt": r.get("excerpt") or "",
    }


@router.get("/collections")
async def list_collections(
    auth: AuthUser = Depends(current_user),
    db: Database = Depends(get_db),
) -> dict:
    async with db.tx(auth.id) as conn:
        rows = await library_repo.list_collections(conn)
        uncategorized = await library_repo.uncategorized_count(conn)
    # repo.list_collections 已返回前端就绪的形状
    # （id/name/parentId/depth/path/fileCount/hasChildren/createdAt），
    # 这里直接透传；切勿再按原始行键（file_count / created_at）二次映射，
    # 否则会 KeyError: 'file_count'（0 条分类时循环不执行，故只在有分类时暴露）。
    collections = rows
    total = uncategorized + sum(c["fileCount"] for c in collections)
    return {"collections": collections, "uncategorized": uncategorized, "total": total}


@router.post("/collections", status_code=201)
async def create_collection(
    body: CollectionIn,
    auth: AuthUser = Depends(current_user),
    db: Database = Depends(get_db),
) -> dict:
    name = body.name.strip()
    if not name:
        raise InvalidInput("分类名不能为空")
    try:
        async with db.tx(auth.id) as conn:
            row = await library_repo.create_collection(
                conn, user_id=auth.id, name=name, parent_id=body.parentId
            )
    except InvalidInput as e:
        raise InvalidInput(str(e))
    if row is None:
        raise DuplicateContent("同分类下已存在同名文件夹")
    return {
        "id": row["id"],
        "name": row["name"],
        "parentId": body.parentId,
        "fileCount": 0,
        "createdAt": row["created_at"],
    }


@router.patch("/collections/{collection_id}")
async def rename_collection(
    collection_id: UUID,
    body: CollectionIn,
    auth: AuthUser = Depends(current_user),
    db: Database = Depends(get_db),
) -> dict:
    name = body.name.strip()
    if not name:
        raise InvalidInput("文件夹名不能为空")
    async with db.tx(auth.id) as conn:
        cur = await conn.execute(
            "select 1 from collections where lower(name) = lower(%s) and id <> %s",
            (name, str(collection_id)),
        )
        if await cur.fetchone():
            raise DuplicateContent("同名文件夹已存在")
        row = await library_repo.rename_collection(conn, collection_id, name)
    if row is None:
        raise NotFound("文件夹不存在")
    return {"id": row["id"], "name": row["name"], "createdAt": row["created_at"]}


@router.delete("/collections/{collection_id}", status_code=204)
async def delete_collection(
    collection_id: UUID,
    auth: AuthUser = Depends(current_user),
    db: Database = Depends(get_db),
) -> None:
    async with db.tx(auth.id) as conn:
        status = await library_repo.delete_collection(conn, collection_id)
    if status == "not_found":
        raise NotFound("分类不存在")
    if status == "has_children":
        raise InvalidInput("该分类下还有子分类，请先处理子分类再删除")


@router.get("/imports")
async def list_imports(
    limit: int = Query(default=60, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    status: Literal['all', 'active', 'queued', 'running', 'done', 'failed', 'skipped'] = Query(default='all'),
    auth: AuthUser = Depends(current_user),
    db: Database = Depends(get_db),
) -> dict:
    """导入状态总览：每个文件到了哪一步、进度多少、跑得多快。

    进度是**阶段级**的（抽取 → 分析 → 向量 → 关联），阶段内部不可细分，
    所以这里如实返回阶段 + 百分比，不合成假的平滑动画。
    """
    async with db.tx(auth.id) as conn:
        rows = await library_repo.list_import_rows(conn, limit=limit, offset=offset, status=status)
        totals = await library_repo.import_totals(conn)
        positions = await library_repo.queued_positions(conn)
        history = await library_repo.recent_ingest_history(conn)

    status_filter = status
    now = datetime.now(UTC)
    items: list[dict] = []

    for r in rows:
        stage = r.get("ingest_stage") or "queued"
        analysis_status = r.get("analysis_status")
        # 兜底：迁移前的老记录阶段仍是 queued，但实际早就完成/失败了
        if stage == "queued" and analysis_status in ("done", "failed", "skipped"):
            stage = analysis_status
        if stage in ACTIVE_STAGES:
            status = "running"
        elif stage == "done":
            status = "done"
        elif stage == "failed":
            status = "failed"
        elif stage == "skipped":
            status = "skipped"
        else:
            status = "queued"

        progress = int(r.get("ingest_progress") or 0)
        if status == "done":
            progress = 100

        chars = max(int(r.get("ingest_chars") or 0), int(r.get("body_chars") or 0))
        started: datetime | None = r.get("ingest_started_at")
        finished: datetime | None = r.get("ingest_finished_at")

        if started is not None:
            wait_ms = max(0, int((started - r["captured_at"]).total_seconds() * 1000))
        else:
            wait_ms = max(0, int((now - r["captured_at"]).total_seconds() * 1000))

        elapsed_ms: int | None = None
        if started is not None:
            end = finished or now
            elapsed_ms = max(0, int((end - started).total_seconds() * 1000))

        # 速度 = 已处理字符 / 处理耗时（不含排队时间）。
        # 不足 0.5 秒的样本会算出夸张数字，这时宁可返回 null 让前端显示"计算中"。
        chars_per_sec: float | None = None
        if chars > 0 and elapsed_ms and elapsed_ms >= 500:
            chars_per_sec = round(chars / (elapsed_ms / 1000), 1)

        step_index, step_total, step_label = STAGE_STEPS.get(
            stage, (1, 4, STAGE_LABELS.get(stage, "处理中"))
        )

        items.append(
            {
                "id": r["id"],
                "title": r.get("title"),
                "fileName": r.get("file_name"),
                "fileExt": r.get("file_ext"),
                "fileSize": r.get("file_size"),
                "status": status,
                "stage": stage,
                "stageLabel": STAGE_LABELS.get(stage, "处理中"),
                "stepIndex": step_index,
                "stepTotal": step_total,
                "stepLabel": step_label,
                "progress": progress,
                "chars": chars,
                "charsPerSec": chars_per_sec,
                "waitMs": wait_ms,
                "elapsedMs": elapsed_ms,
                "queueAhead": max(0, positions.get(str(r["id"]), 1) - 1)
                if status == "queued"
                else 0,
                "attempts": int(r.get("ingest_attempts") or 0),
                "parseError": r.get("parse_error"),
                "capturedAt": r["captured_at"],
                "startedAt": started,
                "finishedAt": finished,
            }
        )

    hist_speeds: list[float] = []
    hist_latencies: list[int] = []
    for h in history:
        s, f = h.get("ingest_started_at"), h.get("ingest_finished_at")
        if not s or not f:
            continue
        sec = (f - s).total_seconds()
        if sec <= 0:
            continue
        hist_latencies.append(int(sec * 1000))
        c = int(h.get("ingest_chars") or 0)
        if c > 0:
            hist_speeds.append(c / sec)

    hist_cps = round(statistics.median(hist_speeds), 1) if hist_speeds else None
    hist_latency = int(statistics.median(hist_latencies)) if hist_latencies else None

    # worker 是不是还活着：最近 60 秒内有任务收尾，说明它在干活，
    # 此时队列里那几条只是还没轮到，不该报"worker 没启动"。
    recently_active = any(
        h.get("ingest_finished_at")
        and (now - h["ingest_finished_at"]).total_seconds() < 60
        for h in history
    )

    # 处理中的任务：按历史平均速度估剩余时间（明确标注"≈"，没有历史就不给）
    for it in items:
        if it["status"] != "running" or hist_cps is None or it["chars"] <= 0:
            it["etaSec"] = None
            continue
        total_sec = it["chars"] / hist_cps
        it["etaSec"] = max(0, round(total_sec * (100 - it["progress"]) / 100))

    counts = totals
    total = totals['total']
    progress_sum = totals['progress_sum']
    oldest = totals['oldest_queued_at']
    oldest_wait_ms = max(0, int((now - oldest).total_seconds() * 1000)) if oldest else 0
    active = counts["queued"] + counts["running"]
    filtered_total = total if status_filter == 'all' else active if status_filter == 'active' else counts[status_filter]
    return {
        "items": items,
        "total": filtered_total,
        "limit": limit,
        "offset": offset,
        "summary": {
            "total": total,
            "queued": counts["queued"],
            "running": counts["running"],
            "done": counts["done"],
            "failed": counts["failed"],
            "skipped": counts["skipped"],
            "active": active,
            "progress": round(progress_sum / total) if total else 0,
            "avgCharsPerSec": hist_cps,
            "avgLatencyMs": hist_latency,
            "oldestWaitSec": round(oldest_wait_ms / 1000),
            # 有排队任务、却没有一个在处理，且最老的已经等了 20 秒以上：
            # 十有八九是 worker 没起来。前端据此给出可操作的提示。
            "workerStalled": counts["queued"] > 0
            and counts["running"] == 0
            and not recently_active
            and oldest_wait_ms > 20_000,
        },
    }


@router.get("/files")
async def list_files(
    collection_id: UUID | None = Query(default=None, alias="collectionId"),
    uncategorized: bool = Query(default=False),
    q: str | None = Query(default=None, max_length=100),
    ext: str | None = Query(default=None, max_length=12),
    limit: int = Query(default=60, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    auth: AuthUser = Depends(current_user),
    db: Database = Depends(get_db),
) -> dict:
    async with db.tx(auth.id) as conn:
        rows, total = await library_repo.list_files(
            conn,
            collection_id=str(collection_id) if collection_id else None,
            uncategorized=uncategorized,
            q=(q or "").strip() or None,
            ext=(ext or "").strip() or None,
            limit=limit,
            offset=offset,
        )
    return {
        "items": [_file_out(r) for r in rows],
        "total": total,
        "limit": limit,
        "offset": offset,
    }


@router.get("/collections/{collection_id}/summary")
async def get_collection_summary(
    collection_id: UUID,
    auth: AuthUser = Depends(current_user),
    db: Database = Depends(get_db),
) -> dict:
    """读取某分类的整合综述缓存，并标注是否过期（底层文件已变动）。"""
    async with db.tx(auth.id) as conn:
        row = await library_repo.get_collection_summary(conn, collection_id)
        if not row:
            return {"exists": False, "contentMd": "", "stale": False}
        current_hash = await library_repo.collection_files_hash(conn, collection_id)
    stale = current_hash != row["src_hash"]
    return {
        "exists": True,
        "contentMd": row["content_md"],
        "model": row["model"],
        "createdAt": row["created_at"],
        "stale": stale,
    }


@router.post("/collections/{collection_id}/consolidate")
async def consolidate(
    collection_id: UUID,
    auth: AuthUser = Depends(current_user),
    db: Database = Depends(get_db),
    models: Models = Depends(get_models),
) -> dict:
    """对该分类（含子孙）下的文件生成/刷新整合综述。"""
    async with db.tx(auth.id) as conn:
        exists = await library_repo.get_collection_summary(conn, collection_id)
    if not exists:
        # 顺手校验分类存在
        async with db.tx(auth.id) as conn:
            cur = await conn.execute(
                "select 1 from collections where id = %s", (str(collection_id),)
            )
            if not await cur.fetchone():
                raise NotFound("分类不存在")
    ctx = ConsolidateContext(db=db, strong_llm=models.strong)
    result = await consolidate_collection(
        ctx, user_id=auth.id, collection_id=collection_id
    )
    return result


@router.patch("/files/{item_id}")
async def move_file(
    item_id: UUID,
    body: MoveIn,
    auth: AuthUser = Depends(current_user),
    db: Database = Depends(get_db),
) -> dict:
    async with db.tx(auth.id) as conn:
        if body.collection_id is not None:
            cur = await conn.execute(
                "select 1 from collections where id = %s", (str(body.collection_id),)
            )
            if not await cur.fetchone():
                raise InvalidInput("文件夹不存在")
        ok = await library_repo.move_file(conn, item_id, body.collection_id)
    if not ok:
        raise NotFound("文件不存在")
    return {"ok": True}


class BatchFilesIn(ApiModel):
    ids: list[UUID] = Field(min_length=1, max_length=200)
    action: Literal["move", "delete"]
    collection_id: UUID | None = None


@router.post("/files/batch")
async def batch_files(
    body: BatchFilesIn,
    auth: AuthUser = Depends(current_user),
    db: Database = Depends(get_db),
) -> dict:
    """批量移动或删除文件。

    逐项执行但只在一次事务里提交；返回真正生效的 id，
    前端据此显示「成功 N / 失败 M」，而不是笼统报一句成功。
    """
    async with db.tx(auth.id) as conn:
        if body.action == "move":
            if body.collection_id is not None:
                cur = await conn.execute(
                    "select 1 from collections where id = %s", (str(body.collection_id),)
                )
                if not await cur.fetchone():
                    raise InvalidInput("文件夹不存在")
            done = await library_repo.batch_move_files(conn, body.ids, body.collection_id)
        else:
            done = await library_repo.batch_delete_files(conn, body.ids)
    done_set = {str(i) for i in done}
    return {
        "updated": [str(i) for i in done],
        "failed": [str(i) for i in body.ids if str(i) not in done_set],
    }


class IngestConflict(AppError):
    status_code = 409
    code = "ingest_running"


@router.post("/files/{item_id}/cancel-ingest")
async def cancel_ingest(
    item_id: UUID,
    auth: AuthUser = Depends(current_user),
    db: Database = Depends(get_db),
    worker_db: Database = Depends(get_worker_db),
) -> dict:
    """取消还没开始的解析任务。

    与「取消上传」是两件事：上传取消在客户端生效；这里取消的是已经入库、
    正在队列里等 worker 的文件。已经开始处理的文件不打断。
    """
    async with worker_db.system_tx() as conn:
        state = await library_repo.cancel_queued_ingest(conn, item_id, auth.id)
    if state == "none":
        raise NotFound("没有排队中的解析任务")
    if state == "running":
        raise IngestConflict("解析已经开始，无法取消，请等待完成")
    async with db.tx(auth.id) as conn:
        await library_repo.mark_ingest_cancelled(conn, item_id)
    return {"status": "cancelled"}
