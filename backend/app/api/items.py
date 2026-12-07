"""记录接口。

新建记录这件事必须"提交即返回"——用户按下回车就该看到东西进列表，
不能等模型分析完。所以这里只做三件很快的事：规范化、落库、投递任务（同一事务）。

分析在后台 worker 里做，前端轮询 `/items/{id}/status` 或者直接看列表里的状态标记。
"""

from __future__ import annotations

import asyncio

import mimetypes
from pathlib import Path
from uuid import UUID

from fastapi import APIRouter, Depends, File, Form, Query, UploadFile
from fastapi.responses import FileResponse

from app.api.deps import AuthUser, current_user, get_db
from app.config import settings
from app.errors import AppError, DuplicateContent, InvalidInput, NotFound
from app.infra.db import Database
from app.infra.fileparse import OPAQUE_EXTS, SUPPORTED_EXTS
from app.infra.filestore import FileStore
from app.infra.textproc import content_hash, extract_url, normalize, segment
from app.repo import infra as infra_repo
from app.repo import records as records_repo
from app.schemas.models import (
    ItemCreatedOut,
    ItemCreateIn,
    ItemOut,
    ItemPatchIn,
    ItemStatusOut,
    Page,
)

router = APIRouter(prefix="/items", tags=["items"])


class ContentConflict(AppError):
    status_code = 409
    code = "content_conflict"


def _base_name(filename: str) -> str:
    """取文件本来的名字：浏览器偶尔会带上本地路径，别把路径存进标题。"""
    return filename.replace("\\", "/").rsplit("/", 1)[-1].strip() or filename


def _to_item_out(item: dict) -> dict:
    analysis = item.get("analysis")
    return {
        "id": item["id"],
        "kind": item["kind"],
        "title": item.get("title"),
        "bodyMd": item["body_md"],
        "rawInput": item["raw_input"],
        "sourceChannel": item["source_channel"],
        "sourceUrl": item.get("source_url"),
        "tags": list(item.get("tags") or []),
        "capturedAt": item["captured_at"],
        "updatedAt": item["updated_at"],
        "analysisStatus": item["analysis_status"],
        "analysisVersion": item["analysis_version"],
        "contentVersion": item.get("content_version", 1),
        "embeddingStatus": item.get("embedding_status", "pending"),
        "userPinned": item["user_pinned"],
        "fileName": item.get("file_name"),
        "mimeType": item.get("mime_type"),
        "fileSize": item.get("file_size"),
        "fileExt": item.get("file_ext"),
        "parseError": item.get("parse_error"),
        "collectionId": item.get("collection_id"),
        "analysis": (
            {
                "summary": analysis["summary"],
                "keyPoints": analysis["key_points"],
                "todosExtracted": analysis["todos_extracted"],
                "confidence": analysis["confidence"],
                "model": analysis["model"],
                "version": analysis["version"],
                "createdAt": analysis["created_at"],
            }
            if analysis
            else None
        ),
        "links": item.get("links") or [],
    }


@router.post("", response_model=ItemCreatedOut, status_code=201)
async def create_item(
    body: ItemCreateIn,
    auth: AuthUser = Depends(current_user),
    db: Database = Depends(get_db),
) -> dict:
    body_md = normalize(body.raw_input)
    text_hash = content_hash(body_md)
    url = body.source_url or extract_url(body_md)
    manual_title = body.title.strip() if body.title else None

    async with db.tx(auth.id) as conn:
        created, duplicate = await records_repo.create_item(
            conn,
            user_id=auth.id,
            kind=body.kind,
            raw_input=body.raw_input,
            body_md=body_md,
            content_hash=text_hash,
            search_text=segment(body_md),
            source_channel=body.source_channel,
            source_url=url,
            title=manual_title,
            title_pinned=manual_title is not None,
        )
        if duplicate is not None:
            raise DuplicateContent(
                "这条内容之前已经记过了",
                detail={"duplicateOf": str(duplicate["id"])},
            )
        assert created is not None

        # 投递任务和落库在同一个事务里：不会出现"记录存了但永远不分析"
        await infra_repo.enqueue(
            conn,
            kind="ingest",
            payload={"itemId": str(created["id"]), "userId": str(auth.id)},
        )

    return {
        "id": created["id"],
        "analysis_status": created["analysis_status"],
        "captured_at": created["captured_at"],
    }


def _allowed_hint() -> str:
    return "、".join(sorted(e.lstrip(".") for e in (SUPPORTED_EXTS | OPAQUE_EXTS)))


@router.post("/upload", response_model=ItemCreatedOut, status_code=201)
async def upload_item(
    file: UploadFile = File(...),
    title: str | None = Form(default=None),
    collection_id: str | None = Form(default=None, alias="collectionId"),
    skip_analysis: bool = Form(default=False, alias="skipAnalysis"),
    auth: AuthUser = Depends(current_user),
    db: Database = Depends(get_db),
) -> dict:
    """上传一个文件记为一条记录。

    这里只做「存盘 + 落库 + 投递任务」——三件都快的事，提交即返回。
    抽文本、分析、切片都在 worker 里做，和纯文本记录走同一条流水线。

    `skipAnalysis=true` 时只存文件、不投递任务，记录标成「已跳过」：
    大文件（几百页 PDF）解析要几分钟，用户可以选择先存着，之后在文件详情里
    点「重新分析」再处理。
    """
    filename = (file.filename or "").strip()
    if not filename:
        raise InvalidInput("缺少文件名")
    ext = Path(filename).suffix.lower()
    if ext not in SUPPORTED_EXTS and ext not in OPAQUE_EXTS:
        raise InvalidInput(f"不支持的文件类型 {ext or '（无扩展名）'}；支持：{_allowed_hint()}")

    store = FileStore()
    key = store.new_key(auth.id, ext)
    try:
        size, digest = await store.save_upload(
            key, file, max_bytes=settings.max_upload_mb * 1024 * 1024
        )
    except ValueError as exc:
        raise InvalidInput(f"文件过大，最大 {settings.max_upload_mb} MB") from exc
    if size == 0:
        store.remove(key)
        raise InvalidInput("文件是空的")

    mime = file.content_type or mimetypes.guess_type(filename)[0] or "application/octet-stream"
    # 资料库显示文件本来的名字（带扩展名），不再用抽取/生成标题顶替。
    # 用户显式传 title 时才覆盖；否则 title = 原始文件名，并由 title_pinned 锁住。
    display_title = (title or _base_name(filename))[:200]

    try:
        async with db.tx(auth.id) as conn:
            cid: str | None = None
            if collection_id:
                try:
                    cid = str(UUID(collection_id))
                except ValueError as exc:
                    raise InvalidInput("collectionId 格式不正确") from exc
                cur = await conn.execute("select id from collections where id = %s", (cid,))
                if not await cur.fetchone():
                    raise InvalidInput("文件夹不存在")

            created, duplicate = await records_repo.create_item(
                conn,
                user_id=auth.id,
                kind="file",
                raw_input="",  # 正文由 worker 抽取后写入 body_md / raw_input
                body_md="",
                content_hash=digest,  # 文件字节哈希：同一文件重复上传即判重
                search_text="",
                source_channel="upload",
                source_url=None,
                title=display_title,
                title_pinned=True,
                file_name=filename[:255],
                mime_type=mime[:120],
                file_size=size,
                file_ext=ext,
                storage_key=key,
                collection_id=cid,
            )
            if duplicate is not None:
                raise DuplicateContent(
                    "这个文件之前已经上传过了",
                    detail={"duplicateOf": str(duplicate["id"])},
                )
            assert created is not None
            if skip_analysis:
                # 只上传：跳过抽取，状态直接落到「已跳过」，不投任务。
                await conn.execute(
                    """
                    update items
                       set ingest_stage = 'skipped', analysis_status = 'skipped',
                           ingest_progress = 0, ingest_finished_at = now(), updated_at = now()
                     where id = %s
                    """,
                    (str(created["id"]),),
                )
                created["analysis_status"] = "skipped"
            else:
                # 与落库同一事务：不会出现"文件存了但永远不会被解析"
                await infra_repo.enqueue(
                    conn,
                    kind="ingest",
                    payload={"itemId": str(created["id"]), "userId": str(auth.id)},
                )
    except Exception:
        # 任何失败都不要留下孤儿文件
        store.remove(key)
        raise

    return {
        "id": created["id"],
        "analysis_status": created["analysis_status"],
        "captured_at": created["captured_at"],
    }


@router.get("/{item_id}/file")
async def download_file(
    item_id: UUID,
    auth: AuthUser = Depends(current_user),
    db: Database = Depends(get_db),
) -> FileResponse:
    """下载原始文件。RLS 保证只能取到自己的记录。"""
    async with db.tx(auth.id) as conn:
        meta = await records_repo.get_file_meta(conn, item_id)
    if not meta or not meta.get("storage_key"):
        raise NotFound("该记录没有关联文件")
    try:
        path = FileStore().abs_path(meta["storage_key"])
    except ValueError as exc:
        raise NotFound("文件路径异常") from exc
    if not path.exists():
        raise NotFound("文件已丢失")
    filename = meta.get("file_name") or f"{item_id}{path.suffix}"
    return FileResponse(
        path,
        filename=filename,
        media_type=meta.get("mime_type") or "application/octet-stream",
    )


@router.get("/{item_id}/preview.pdf")
async def preview_as_pdf(
    item_id: UUID,
    auth: AuthUser = Depends(current_user),
    db: Database = Depends(get_db),
) -> FileResponse:
    """把 docx/xlsx/pptx 转成 PDF 供手机预览（LibreOffice，按内容哈希缓存）。

    手机 WebView 渲染不了 Office 文档，纯前端库会丢掉版式；转成 PDF 后
    直接复用 App 里的 PDF 阅读器（连续滚动/缩放/全屏）。
    """
    async with db.tx(auth.id) as conn:
        meta = await records_repo.get_file_meta(conn, item_id)
    if not meta or not meta.get("storage_key"):
        raise NotFound("该记录没有关联文件")

    ext = (meta.get("file_ext") or "").lower()
    if not ext:
        # 老记录可能没写 file_ext：从文件名或存储键兜底推断
        ext = Path(meta.get("file_name") or meta.get("storage_key") or "").suffix.lower()
    try:
        src = FileStore().abs_path(meta["storage_key"])
    except ValueError as exc:
        raise NotFound("文件路径异常") from exc
    if not src.exists():
        raise NotFound("文件已丢失")

    # 本来就是 PDF：直接给原件，不浪费一次转换
    from app.infra.office_convert import CONVERTIBLE_EXTS, ConvertError, convert_to_pdf

    if ext == ".pdf":
        return FileResponse(src, filename=f"{item_id}.pdf", media_type="application/pdf")
    if ext not in CONVERTIBLE_EXTS:
        raise InvalidInput(f"{ext or '该类型'} 不支持转 PDF 预览")

    try:
        out = await asyncio.to_thread(convert_to_pdf, src, ext)
    except ConvertError as exc:
        raise InvalidInput(str(exc)) from exc
    return FileResponse(out, filename=f"{item_id}.pdf", media_type="application/pdf")


@router.get("", response_model=Page[ItemOut])
async def list_items(
    auth: AuthUser = Depends(current_user),
    db: Database = Depends(get_db),
    limit: int = Query(default=30, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    kind: str | None = None,
    excludeKind: str | None = None,
    tag: str | None = None,
    q: str | None = None,
    status: str | None = None,
) -> dict:
    """`excludeKind` 供笔记页排除 file：文件只在资料库出现。"""
    async with db.tx(auth.id) as conn:
        rows, total = await records_repo.list_items(
            conn,
            limit=limit,
            offset=offset,
            kind=kind,
            exclude_kind=excludeKind,
            tag=tag,
            q=q,
            status=status,
        )
    return {
        "items": [_to_item_out(r) for r in rows],
        "total": total,
        "limit": limit,
        "offset": offset,
    }


@router.get("/{item_id}", response_model=ItemOut)
async def get_item(
    item_id: UUID,
    auth: AuthUser = Depends(current_user),
    db: Database = Depends(get_db),
) -> dict:
    async with db.tx(auth.id) as conn:
        item = await records_repo.get_item(conn, item_id)
        if not item:
            raise NotFound("记录不存在或已删除")
        item["links"] = await records_repo.get_links(conn, item_id)
    return _to_item_out(item)


@router.patch("/{item_id}", response_model=ItemOut)
async def patch_item(
    item_id: UUID,
    body: ItemPatchIn,
    auth: AuthUser = Depends(current_user),
    db: Database = Depends(get_db),
) -> dict:
    normalized = normalize(body.body_md) if body.body_md is not None else None
    async with db.tx(auth.id) as conn:
        # 锁覆盖版本检查、写入和任务投递，不能先读版本再无条件写入。
        current = await records_repo.get_item(conn, item_id, with_analysis=False, for_update=True)
        if not current:
            raise NotFound("记录不存在或已删除")
        if body.content_version is not None and body.content_version != current["content_version"]:
            raise ContentConflict(
                "记录已在其他位置修改，本地编辑内容仍保留，请对比最新版本",
                detail={"contentVersion": current["content_version"]},
            )
        body_changed = normalized is not None and normalized != current["body_md"]
        item = await records_repo.patch_item(
            conn,
            item_id,
            title=body.title,
            body_md=normalized if body_changed else None,
            kind=body.kind,
            tags=body.tags,
            content_version=current["content_version"],
            body_search_text=segment(normalized) if body_changed and normalized is not None else None,
            body_hash=content_hash(normalized) if body_changed and normalized is not None else None,
        )
        if not item:
            raise NotFound("记录不存在或已删除")
        if body_changed:
            await records_repo.delete_outgoing_links(conn, item_id)
            # 正文变了：上一轮的阶段/耗时不再代表这一轮，进度清零重排
            await records_repo.reset_ingest(conn, item_id)
            await infra_repo.enqueue(
                conn,
                kind="ingest",
                payload={"itemId": str(item_id), "userId": str(auth.id)},
            )
        item["links"] = await records_repo.get_links(conn, item_id)
    return _to_item_out(item)


@router.delete("/{item_id}", status_code=204)
async def delete_item(
    item_id: UUID,
    auth: AuthUser = Depends(current_user),
    db: Database = Depends(get_db),
) -> None:
    """软删除。

    原文留在库里（`deleted_at` 非空），但所有查询都带 `deleted_at is null`，
    用户视角就是删掉了。这样做是为了给"误删"留一条后路。
    真要硬删走 `scripts/purge.py`，那是显式动作。
    """
    async with db.tx(auth.id) as conn:
        ok = await records_repo.soft_delete_item(conn, item_id)
    if not ok:
        raise NotFound("记录不存在或已删除")


@router.get("/{item_id}/status", response_model=ItemStatusOut)
async def item_status(
    item_id: UUID,
    auth: AuthUser = Depends(current_user),
    db: Database = Depends(get_db),
) -> dict:
    async with db.tx(auth.id) as conn:
        cur = await conn.execute(
            "select id, analysis_status, analysis_version from items "
            "where id = %s and deleted_at is null",
            (str(item_id),),
        )
        row = await cur.fetchone()
    if not row:
        raise NotFound("记录不存在或已删除")
    return {
        "id": row["id"],
        "analysisStatus": row["analysis_status"],
        "analysisVersion": row["analysis_version"],
        "errorCode": None,
    }


@router.post("/{item_id}/reanalyze", response_model=ItemStatusOut, status_code=202)
async def reanalyze(
    item_id: UUID,
    auth: AuthUser = Depends(current_user),
    db: Database = Depends(get_db),
) -> dict:
    """重新分析。用户看到"分析失败"时点那个按钮就是走这里。"""
    async with db.tx(auth.id) as conn:
        item = await records_repo.get_item(conn, item_id, with_analysis=False)
        if not item:
            raise NotFound("记录不存在或已删除")
        await records_repo.set_analysis_status(conn, item_id, "pending")
        await records_repo.reset_ingest(conn, item_id)
        await infra_repo.enqueue(
            conn,
            kind="ingest",
            payload={"itemId": str(item_id), "userId": str(auth.id)},
        )
    return {
        "id": item_id,
        "analysisStatus": "pending",
        "analysisVersion": item["analysis_version"],
        "errorCode": None,
    }
