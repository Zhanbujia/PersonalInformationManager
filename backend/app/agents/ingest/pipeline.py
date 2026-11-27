"""路径一：记录入库的四步流水线。

**这里没有 Agent，也没有循环。** 四步是固定的：规范化 → 分析 → 向量化 → 建关联。
每一步做什么、失败怎么办，都是写死的，不存在"模型决定下一步"。

为什么这样设计：一条记录的处理成本必须低、延迟必须可预测。
把它塞进一个 agent 循环，会让"记一句话"变成"一次需要 2~4 秒的推理任务"，
而且同一段话每次分类结果可能不同。

每一步都单独开事务，**不在 LLM 调用期间持有数据库事务**——
一次模型调用要几秒，持有事务会占着连接不放。
"""

from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass
from uuid import UUID

from app.agents.ingest.embed import build_chunks
from app.agents.ingest.extract import Extractor
from app.agents.ingest.link import link_item
from app.agents.ingest.prompt import INGEST_VERSION
from app.config import settings
from app.infra.db import Database
from app.infra.fileparse import IMAGE_EXTS, OPAQUE_EXTS, FileParseError, UnsupportedFileType, extract_text
from app.infra.filestore import FileStore
from app.infra.textproc import content_hash, normalize, segment, truncate_for_analysis
from app.repo import infra as infra_repo
from app.repo import records

logger = logging.getLogger(__name__)

# 分析回写：标题有独立锁，手填标题时仍让模型生成 kind/tags。
INGEST_METADATA_SQL = """
update items
   set kind = case when user_pinned or storage_key is not null
                   then kind else %s end,
       title = case when title_pinned or user_pinned or storage_key is not null
                    then title else %s end,
       tags = case when user_pinned then tags else %s end
 where id = %s
"""


@dataclass
class IngestContext:
    db: Database
    extractor: Extractor
    embeddings: object


def _idem(user_id: UUID, item_id: UUID, step: str, key: str) -> str:
    """入库结果属于具体记录和提示版本，不能只按正文跨记录复用。"""
    return f"ingest:{user_id}:{item_id}:{step}:{key}:{INGEST_VERSION}"


async def run_ingest(ctx: IngestContext, *, user_id: UUID, item_id: UUID) -> dict:
    """执行整条流水线。返回摘要（供日志与测试用）。

    失败处理：任何一步失败都把 `analysis_status` 置为 failed 并记录 error_code，
    **但原文一定还在**。前端显示"分析失败，点击重试"，用户点一下就能重跑。
    """
    started = time.perf_counter()
    stats: dict = {"item_id": str(item_id), "steps": {}}

    # ---------- 步骤 0：文件抽取（仅文件类，且正文还没抽出来）----------
    # 放在规范化之前：解析是阻塞的 CPU/IO 活，用 to_thread 别卡住事件循环；
    # 解析失败写 parse_error 并终止，别拿空文本去调模型（那只会产出空分析）。
    async with ctx.db.tx(user_id) as conn:
        head = await records.get_item_for_worker(conn, item_id)
        if head is not None:
            # 标记"轮到我了"：记开始时间、尝试次数，并把进度推到第一阶段。
            # 文件记录先抽正文，纯文本直接从规范化开始。
            need_extract = bool(head.get("storage_key")) and not (
                head.get("body_md") or ""
            ).strip()
            await records.start_ingest(
                conn,
                item_id,
                stage="extract" if need_extract else "normalize",
                chars=len(head.get("body_md") or ""),
            )
    if head is None:
        logger.warning("记录不存在或已删除 item=%s", item_id)
        return {"skipped": "not_found"}

    if head.get("storage_key") and not (head.get("body_md") or "").strip():
        ext = head.get("file_ext") or ""
        if ext.lower() in OPAQUE_EXTS:
            # 图片/思维导图/老版 Office：不做文字抽取，只保留原件供 App 内预览
            reason = (
                "图片文件，不做文字识别（可直接预览原图）"
                if ext.lower() in IMAGE_EXTS
                else "该格式已保存原件，可在 App 内预览；暂不参与全文检索"
            )
            async with ctx.db.tx(user_id) as conn:
                await records.set_parse_error(conn, item_id, status="skipped", error=reason)
                await records.finish_ingest(conn, item_id, stage="skipped")
            stats["steps"]["extract"] = "skipped:opaque"
            stats["latency_ms"] = int((time.perf_counter() - started) * 1000)
            return stats
        try:
            path = FileStore().abs_path(head["storage_key"])
            text = await asyncio.to_thread(
                extract_text, path, ext, max_chars=settings.max_extract_chars
            )
        except UnsupportedFileType as exc:
            async with ctx.db.tx(user_id) as conn:
                await records.set_parse_error(conn, item_id, status="failed", error=str(exc))
                await records.finish_ingest(conn, item_id, stage="failed")
            logger.warning("不支持的文件类型 item=%s err=%s", item_id, exc)
            stats["steps"]["extract"] = f"failed:{type(exc).__name__}"
            stats["error"] = str(exc)[:300]
            stats["latency_ms"] = int((time.perf_counter() - started) * 1000)
            return stats
        except (FileParseError, OSError) as exc:
            async with ctx.db.tx(user_id) as conn:
                await records.set_parse_error(conn, item_id, status="failed", error=str(exc))
                await records.finish_ingest(conn, item_id, stage="failed")
            logger.warning("文件解析失败 item=%s err=%s", item_id, exc)
            stats["steps"]["extract"] = f"failed:{type(exc).__name__}"
            stats["error"] = str(exc)[:300]
            stats["latency_ms"] = int((time.perf_counter() - started) * 1000)
            return stats
        except Exception as exc:  # noqa: BLE001 - 解析器内部的意外也要落成可读错误
            async with ctx.db.tx(user_id) as conn:
                await records.set_parse_error(
                    conn, item_id, status="failed", error=f"解析异常：{exc}"
                )
                await records.finish_ingest(conn, item_id, stage="failed")
            logger.exception("文件解析异常 item=%s", item_id)
            stats["steps"]["extract"] = f"failed:{type(exc).__name__}"
            stats["error"] = str(exc)[:300]
            stats["latency_ms"] = int((time.perf_counter() - started) * 1000)
            return stats

        extracted = normalize(text)
        if not extracted:
            async with ctx.db.tx(user_id) as conn:
                await records.set_parse_error(
                    conn, item_id, status="skipped", error="未提取到文字（可能是扫描件或空文件）"
                )
                await records.finish_ingest(conn, item_id, stage="skipped")
            stats["steps"]["extract"] = "skipped:empty"
            stats["latency_ms"] = int((time.perf_counter() - started) * 1000)
            return stats

        search_text = segment(extracted)
        async with ctx.db.tx(user_id) as conn:
            await records.set_extracted_text(
                conn,
                item_id,
                body_md=extracted,
                raw_input=text,
                search_text=search_text,
            )
            # 正文已落库：吞吐基数就是正文字符数
            await records.advance_ingest(
                conn, item_id, stage="normalize", chars=len(extracted)
            )
        stats["steps"]["extract"] = f"ok:{len(extracted)}"
    else:
        stats["steps"]["extract"] = "skip"

    # ---------- 步骤 1：规范化 ----------
    async with ctx.db.tx(user_id) as conn:
        item = await records.get_item_for_worker(conn, item_id)
        if item is None:
            logger.warning("记录不存在或已删除 item=%s", item_id)
            return {"skipped": "not_found"}

        body = normalize(item["body_md"] or item["raw_input"])
        if not body:
            await records.set_analysis_status(conn, item_id, "skipped")
            await records.finish_ingest(conn, item_id, stage="skipped")
            return {"skipped": "empty"}

        text_hash = content_hash(body)
        if body != item["body_md"]:
            # 规范化结果与库里不一致（比如老数据），修一次
            cur = await conn.execute(
                "update items set body_md = %s, search_text = %s, body_hash = %s, "
                "content_hash = case when storage_key is null then %s else content_hash end "
                "where id = %s",
                (body, segment(body), text_hash, text_hash, str(item_id)),
            )
            if cur.rowcount == 0:
                logger.error("规范化回写命中 0 行 item=%s（可能是 RLS 未设置 user_id）", item_id)
                raise RuntimeError("规范化回写失败：影响行数为 0")

        await records.set_analysis_status(conn, item_id, "running")
        # 进入分析阶段：正文已定长，吞吐基数取正文字符数
        await records.advance_ingest(conn, item_id, stage="analyze", chars=len(body))
    stats["steps"]["normalize"] = "ok"

    # ---------- 步骤 2：分析（调模型）----------
    analyze_text = truncate_for_analysis(
        body, settings.analyze_head_chars, settings.analyze_tail_chars
    )
    try:
        async with ctx.db.tx(user_id) as conn:
            run = await infra_repo.start_run(
                conn,
                user_id=user_id,
                kind="ingest",
                idem_key=_idem(user_id, item_id, "analyze", text_hash),
                step="analyze",
                input_hash=text_hash,
            )
            reuse = run is None
        if reuse:
            logger.info("分析结果复用（幂等命中） item=%s", item_id)
            stats["steps"]["analyze"] = "reused"
        else:
            assert run is not None
            attempt_started = time.perf_counter()
            analysis, key_points, todos, (tin, tout) = await ctx.extractor.run(analyze_text)

            async with ctx.db.tx(user_id) as conn:
                version = await records.next_analysis_version(conn, item_id)
                await records.insert_analysis(
                    conn,
                    item_id=item_id,
                    version=version,
                    summary=analysis.summary,
                    key_points=key_points,
                    todos_extracted=todos,
                    confidence=float(analysis.confidence),
                    model=settings.fast_model
                    if settings.extract_model_tier == "fast"
                    else settings.strong_model,
                    prompt_version=INGEST_VERSION,
                    raw_json=analysis.model_dump(),
                    source_hash=text_hash,
                )
                # 模型判定的 kind / title / tags 回写到主表（用户填/改过的 metadata 不动）。
                # title_pinned 独立于 user_pinned：记一笔时手填了标题，只锁标题，
                # 类型和标签仍交给模型生成。文件记录显示原始文件名，标题也不让模型覆盖。
                await conn.execute(
                    INGEST_METADATA_SQL,
                    (analysis.kind, analysis.title[:200], analysis.tags[:8], str(item_id)),
                )
                await infra_repo.finish_run(
                    conn,
                    run_id=run["id"],
                    status="succeeded",
                    output_ref={"version": version, "keyPoints": len(key_points)},
                    tokens_in=tin,
                    tokens_out=tout,
                    latency_ms=int((time.perf_counter() - attempt_started) * 1000),
                )
                await infra_repo.record_usage(
                    conn,
                    user_id=user_id,
                    path="ingest",
                    model=settings.fast_model,
                    tokens_in=tin,
                    tokens_out=tout,
                )
                # 分析结果已落库，下一步切片向量化
                await records.advance_ingest(conn, item_id, stage="embed")
            stats["steps"]["analyze"] = "ok"
            stats["analysis"] = {
                "kind": analysis.kind,
                "title": analysis.title,
                "keyPoints": len(key_points),
                "todos": len(todos),
            }

    except Exception as exc:  # noqa: BLE001
        logger.exception("分析失败 item=%s", item_id)
        async with ctx.db.tx(user_id) as conn:
            await records.set_analysis_status(conn, item_id, "failed")
            await records.finish_ingest(conn, item_id, stage="failed")
        stats["steps"]["analyze"] = f"failed:{type(exc).__name__}"
        stats["error"] = str(exc)[:300]
        stats["latency_ms"] = int((time.perf_counter() - started) * 1000)
        return stats

    # ---------- 步骤 3：切片 + 向量 ----------
    try:
        chunks, embed_model = await build_chunks(body, ctx.embeddings)
        async with ctx.db.tx(user_id) as conn:
            n = await records.replace_chunks(
                conn, item_id=item_id, user_id=user_id, chunks=chunks, model=embed_model
            )
            missing = await records.chunks_without_vectors(conn, item_id)
            embed_status = "ready" if n and missing == 0 else "partial" if n else "skipped"
            await records.set_embedding_status(conn, item_id, embed_status)
            await records.advance_ingest(conn, item_id, stage="link")
        stats["steps"]["embed"] = f"ok:{n}"
    except Exception as exc:  # noqa: BLE001
        logger.exception("切片失败 item=%s", item_id)
        async with ctx.db.tx(user_id) as conn:
            await records.set_embedding_status(conn, item_id, "failed")
        stats["steps"]["embed"] = f"failed:{type(exc).__name__}"

    # ---------- 步骤 4：建关联 ----------
    try:
        async with ctx.db.tx(user_id) as conn:
            await records.delete_outgoing_links(conn, item_id)
            links = await link_item(conn, item_id=item_id, user_id=user_id)
        stats["steps"]["link"] = f"ok:{len(links)}"
    except Exception as exc:  # noqa: BLE001
        logger.exception("建关联失败 item=%s", item_id)
        stats["steps"]["link"] = f"failed:{type(exc).__name__}"

    # ---------- 收尾 ----------
    async with ctx.db.tx(user_id) as conn:
        # 处理期间用户可能把这条删了，收尾前确认一次，别给已删除的记录改状态
        item = await records.get_item_for_worker(conn, item_id)
        if item is None:
            stats["analysis_status"] = "skipped"
            stats["skipped"] = "deleted_during_ingest"
            return stats
        has_analysis = (
            await records.latest_analysis(conn, item_id, source_hash=text_hash) is not None
        )
        await records.set_analysis_status(conn, item_id, "done" if has_analysis else "failed")
        await records.finish_ingest(
            conn, item_id, stage="done" if has_analysis else "failed"
        )

    stats["analysis_status"] = "done" if has_analysis else "failed"
    stats["latency_ms"] = int((time.perf_counter() - started) * 1000)
    logger.info("入库完成 %s", stats)
    return stats
