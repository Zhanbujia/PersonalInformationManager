"""笔记接口：笔记本树 + 长文。

两件刻意不做的事：

1. **不投递任何后台任务**。笔记是人工组织的正文，改动不触发分析/向量化；
   用户已定案「笔记不参与问一句」，所以这里连 embedding 都不产生。
2. **不返回整篇正文到列表里**。列表只给摘要，正文走详情接口，
   否则上百篇长文的一次列表请求会拖几百 KB。

并发：正文保存带 `contentVersion` 乐观锁。两个标签页同时改时，
后到的一次拿 409 + 最新版本号，前端保留本页内容提示「已在别处更新」，
不静默覆盖——这套语义在 `Capture.vue` 已经跑过，不重新发明。
"""

from __future__ import annotations

from pathlib import Path
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, File, Query, UploadFile
from fastapi.responses import FileResponse
from pydantic import Field

from app.api.deps import AuthUser, current_user, get_db
from app.config import settings
from app.errors import InvalidInput, NotFound, VersionConflict
from app.infra.db import Database
from app.infra.filestore import FileStore
from app.infra.security import sign_capability, verify_capability
from app.repo import notes as repo
from app.repo.notes import IMAGE_MIME, MAX_IMAGE_BYTES, MAX_NOTE_BODY, TRASH_RETENTION_DAYS
from app.schemas.models import ApiModel

router = APIRouter(tags=["notes"])

MAX_TITLE = 200
MAX_TAGS = 20
MAX_TAG_LEN = 24


class NotebookIn(ApiModel):
    name: str = Field(min_length=1, max_length=80)
    parentId: UUID | None = None


class NotebookReorderIn(ApiModel):
    """同级重排：`ids` 是新顺序，`parentId` 必须与之匹配（根级传 null）。"""

    parentId: UUID | None = None
    ids: list[UUID] = Field(default_factory=list)


class NoteCreateIn(ApiModel):
    title: str = ""
    bodyHtml: str = ""
    notebookId: UUID | None = None
    tags: list[str] = Field(default_factory=list)


class NoteUpdateIn(ApiModel):
    title: str | None = None
    bodyHtml: str | None = None
    notebookId: UUID | None = None
    pinned: bool | None = None
    tags: list[str] | None = None
    contentVersion: int | None = Field(default=None, ge=1)


def _clean_title(title: str | None) -> str:
    t = (title or "").strip()
    if len(t) > MAX_TITLE:
        # 标题过长就截断而不是报错：用户在标题行粘了一大段是常见手滑，
        # 直接 400 会让他丢掉刚写的正文
        t = t[:MAX_TITLE]
    return t


def _check_body(body: str) -> str:
    if len(body) > MAX_NOTE_BODY:
        raise InvalidInput(f"单篇笔记上限 {MAX_NOTE_BODY // 10000} 万字符，更长的内容请存到资料库")
    return body


def _clean_tags(tags: list[str] | None) -> list[str] | None:
    """标签清洗：去空白、去掉用户顺手打的 `#`、去重（不分大小写）、限长限量。

    去重放服务端而不是只靠前端：多标签输入框、接口调用、未来的批量打标签
    都会走到这里，重复标签会让筛选器里出现两个一模一样的条目。
    """
    if tags is None:
        return None
    out: list[str] = []
    seen: set[str] = set()
    for raw in tags:
        t = (raw or "").strip().lstrip("#").strip()
        if not t:
            continue
        t = t[:MAX_TAG_LEN]
        key = t.casefold()
        if key in seen:
            continue
        seen.add(key)
        out.append(t)
        if len(out) >= MAX_TAGS:
            break
    return out


async def _ensure_notebook(conn, notebook_id: UUID | None) -> None:
    """校验目标笔记本属于当前用户。

    RLS 管得住读，管不住外键：`notes.notebook_id` 指向别人的笔记本时，
    外键约束检查不受 RLS 限制，会静默写进去。所以这里必须显式查一次。
    """
    if notebook_id is None:
        return
    cur = await conn.execute("select 1 from notebooks where id = %s", (str(notebook_id),))
    if await cur.fetchone() is None:
        raise NotFound("目标笔记本不存在")


# ------------------------------------------------------------------ 笔记本


@router.get("/notebooks")
async def list_notebooks(
    auth: AuthUser = Depends(current_user),
    db: Database = Depends(get_db),
) -> dict:
    async with db.tx(auth.id) as conn:
        rows = await repo.list_notebooks(conn)
    return {"notebooks": rows, "total": len(rows)}


@router.post("/notebooks", status_code=201)
async def create_notebook(
    body: NotebookIn,
    auth: AuthUser = Depends(current_user),
    db: Database = Depends(get_db),
) -> dict:
    name = body.name.strip()
    if not name:
        raise InvalidInput("笔记本名不能为空")
    async with db.tx(auth.id) as conn:
        await _ensure_notebook(conn, body.parentId)
        try:
            row = await repo.create_notebook(
                conn, user_id=auth.id, name=name, parent_id=body.parentId
            )
        except ValueError as e:
            raise InvalidInput(str(e))
    if row is None:
        raise InvalidInput("同一层下已有同名笔记本")
    return row


@router.patch("/notebooks/reorder")
async def reorder_notebooks(
    body: NotebookReorderIn,
    auth: AuthUser = Depends(current_user),
    db: Database = Depends(get_db),
) -> dict:
    """同级笔记本重排。

    注意顺序：这条必须定义在 `PATCH /notebooks/{notebook_id}` 之前，
    否则 "reorder" 会被当成 UUID 解析，直接 422。
    """
    ids = repo.normalize_notebook_order(body.ids)
    if not ids:
        raise InvalidInput("顺序为空")
    async with db.tx(auth.id) as conn:
        updated = await repo.reorder_notebooks(conn, parent_id=body.parentId, ids=ids)
        # 有任何一条不属于这一层就整体回滚：部分更新会留下
        # 「一半新顺序、一半旧顺序」的 sort_order，看起来像随机乱序
        if updated != len(ids):
            raise InvalidInput("有笔记本已不在原来的层级，请刷新后再试")
    return {"ok": True, "updated": updated}


@router.patch("/notebooks/{notebook_id}")
async def rename_notebook(
    notebook_id: UUID,
    body: NotebookIn,
    auth: AuthUser = Depends(current_user),
    db: Database = Depends(get_db),
) -> dict:
    name = body.name.strip()
    if not name:
        raise InvalidInput("笔记本名不能为空")
    async with db.tx(auth.id) as conn:
        row = await repo.rename_notebook(conn, notebook_id, name)
    if row is None:
        raise NotFound("笔记本不存在")
    return row


@router.delete("/notebooks/{notebook_id}")
async def delete_notebook(
    notebook_id: UUID,
    auth: AuthUser = Depends(current_user),
    db: Database = Depends(get_db),
) -> dict:
    async with db.tx(auth.id) as conn:
        ok = await repo.delete_notebook(conn, notebook_id)
    if ok == "missing":
        raise NotFound("笔记本不存在")
    if ok == "last":
        # 全删光会让笔记无处可去，而左栏已经没有「未分类」入口了
        raise InvalidInput("至少保留一个笔记本：先把笔记移到别处再删")
    return {"ok": True}


# --------------------------------------------------------------------- 笔记


@router.get("/notes")
async def list_notes(
    auth: AuthUser = Depends(current_user),
    db: Database = Depends(get_db),
    notebookId: UUID | None = None,
    uncategorized: bool = False,
    pinned: bool = False,
    tag: str | None = None,
    q: str | None = None,
    sort: Literal["updated", "created"] = "updated",
    limit: int = Query(default=30, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
) -> dict:
    keyword = (q or "").strip() or None
    tag_name = (tag or "").strip() or None
    async with db.tx(auth.id) as conn:
        rows, total = await repo.list_notes(
            conn,
            limit=limit,
            offset=offset,
            notebook_id=notebookId,
            uncategorized=uncategorized,
            pinned=pinned,
            tag=tag_name,
            q=keyword,
            sort=sort,
        )
    return {"items": rows, "total": total, "limit": limit, "offset": offset}


@router.get("/notes/stats")
async def get_note_stats(
    auth: AuthUser = Depends(current_user),
    db: Database = Depends(get_db),
) -> dict:
    """左栏的计数徽记（全部 / 置顶 / 未分类 / 回收站），一次请求取齐。"""
    async with db.tx(auth.id) as conn:
        return await repo.note_stats(conn)


# 注意顺序：`/notes/trash` 与 `/notes/tags` 必须定义在 `/notes/{note_id}` 之前，
# 否则 "trash" 会被当成 UUID 解析，直接 422。


@router.get("/notes/trash")
async def list_trash(
    auth: AuthUser = Depends(current_user),
    db: Database = Depends(get_db),
    limit: int = Query(default=30, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
) -> dict:
    async with db.tx(auth.id) as conn:
        # 惰性过期：先清掉超过保留期的，再返回剩下的。
        # 放在读接口里是有意的——worker 没有周期调度器，而用户打开回收站
        # 这件事本身就是「该清理了」的最自然信号。
        await repo.purge_expired_notes(conn)
        rows, total = await repo.list_deleted_notes(conn, limit=limit, offset=offset)
    return {
        "items": rows,
        "total": total,
        "limit": limit,
        "offset": offset,
        "retentionDays": TRASH_RETENTION_DAYS,
    }


@router.get("/notes/tags")
async def list_tags(
    auth: AuthUser = Depends(current_user),
    db: Database = Depends(get_db),
) -> dict:
    async with db.tx(auth.id) as conn:
        rows = await repo.list_tags(conn)
    return {"items": rows, "total": len(rows)}


# ------------------------------------------------------------------ 正文插图
#
# 图片走「文件 + 一行元数据」，正文里只留 URL。URL 自带能力串：
# `<img>` 不会带 Authorization 头，所以图片必须能靠 URL 自证（见 security.sign_capability）。
# 能力串只绑定 (图片 id, 用户 id)，不是用户 JWT——URL 进日志也只泄漏这一张图。


def _image_path(image_id: object, user_id: object) -> str:
    """API 基址内的相对路径，前端拼上 `getApiBase()` 就能直接塞进 `<img src>`。"""
    sig = sign_capability("noteimg", f"{image_id}:{user_id}", settings.jwt_secret)
    return f"/notes/images/{image_id}?u={user_id}&k={sig}"


def _drop_files(keys: list[str]) -> None:
    """存储文件的物理删除。放在事务提交之后做，避免回滚了文件却没了。"""
    if not keys:
        return
    store = FileStore()
    for key in keys:
        store.remove(key)


@router.post("/notes/images", status_code=201)
async def upload_note_image(
    file: UploadFile = File(...),
    auth: AuthUser = Depends(current_user),
    db: Database = Depends(get_db),
) -> dict:
    """上传正文插图。只收位图，不收 SVG（SVG 能带脚本）。"""
    filename = (file.filename or "").strip() or "image"
    ext = Path(filename).suffix.lower()
    mime = IMAGE_MIME.get(ext)
    if mime is None:
        raise InvalidInput("只支持 PNG / JPG / GIF / WEBP 图片")

    store = FileStore()
    key = store.new_key(auth.id, ext)
    try:
        size, _digest = await store.save_upload(key, file, max_bytes=MAX_IMAGE_BYTES)
    except ValueError as exc:
        raise InvalidInput(f"单张图片最大 {MAX_IMAGE_BYTES // (1024 * 1024)} MB") from exc
    if size == 0:
        store.remove(key)
        raise InvalidInput("图片是空的")

    async with db.tx(auth.id) as conn:
        row = await repo.create_image(
            conn,
            user_id=auth.id,
            storage_key=key,
            file_name=filename[:120],
            mime_type=mime,
            byte_size=size,
        )
    path = _image_path(row["id"], auth.id)
    return {**row, "path": path, "url": path}


@router.get("/notes/images/{image_id}")
async def get_note_image(
    image_id: UUID,
    u: UUID,
    k: str = "",
    db: Database = Depends(get_db),
) -> FileResponse:
    """读插图。**不要求登录**，靠 URL 里的能力串授权。

    签名里绑了用户 id，所以打开的仍是这个用户的租户事务——签名对不上用户时
    RLS 直接查不到行，等于双层校验，而不是"绕过 RLS 查全局"。
    """
    if not verify_capability("noteimg", f"{image_id}:{u}", k, settings.jwt_secret):
        raise NotFound("图片不存在")
    async with db.tx(u) as conn:
        row = await repo.get_image(conn, image_id)
    if row is None:
        raise NotFound("图片不存在")
    try:
        path = FileStore().abs_path(row["storageKey"])
    except ValueError as exc:
        raise NotFound("图片路径异常") from exc
    if not path.exists():
        raise NotFound("图片已丢失")
    return FileResponse(
        path,
        media_type=row["mimeType"],
        # 插图 URL 是确定性的（内容不会变），可以长缓存；
        # 但只能缓存在本地，别进共享代理
        headers={"Cache-Control": "private, max-age=31536000, immutable"},
    )


@router.delete("/notes/trash")
async def empty_trash(
    auth: AuthUser = Depends(current_user),
    db: Database = Depends(get_db),
) -> dict:
    """清空回收站：物理删除全部已删笔记及其版本历史，不可撤销。"""
    async with db.tx(auth.id) as conn:
        n = await repo.purge_all_deleted(conn)
        # 正文没了，插图自然没人引用；顺带清掉，别留下"看不见但还在占盘"的文件
        orphans = await repo.sweep_orphan_images(conn)
    _drop_files(orphans)
    return {"ok": True, "deleted": n}


@router.post("/notes/{note_id}/restore")
async def restore_note(
    note_id: UUID,
    auth: AuthUser = Depends(current_user),
    db: Database = Depends(get_db),
) -> dict:
    async with db.tx(auth.id) as conn:
        ok = await repo.restore_note(conn, note_id)
        if not ok:
            raise NotFound("回收站里没有这篇笔记")
        row = await repo.get_note(conn, note_id)
    return row


@router.delete("/notes/{note_id}/purge")
async def purge_note(
    note_id: UUID,
    auth: AuthUser = Depends(current_user),
    db: Database = Depends(get_db),
) -> dict:
    async with db.tx(auth.id) as conn:
        ok = await repo.purge_note(conn, note_id)
        orphans = await repo.sweep_orphan_images(conn) if ok else []
    if not ok:
        raise NotFound("回收站里没有这篇笔记")
    _drop_files(orphans)
    return {"ok": True}


@router.post("/notes", status_code=201)
async def create_note(
    body: NoteCreateIn,
    auth: AuthUser = Depends(current_user),
    db: Database = Depends(get_db),
) -> dict:
    _check_body(body.bodyHtml)
    async with db.tx(auth.id) as conn:
        # 前端已经没有「未分类」入口了：没指定笔记本时落到第一本（没有就建收件箱），
        # 否则新建的笔记会写进去但谁也看不见
        notebook_id = body.notebookId or await repo.default_notebook_id(conn, user_id=auth.id)
        await _ensure_notebook(conn, notebook_id)
        row = await repo.create_note(
            conn,
            user_id=auth.id,
            title=_clean_title(body.title),
            body_html=body.bodyHtml,
            notebook_id=notebook_id,
            tags=_clean_tags(body.tags),
        )
    return row


@router.get("/notes/{note_id}")
async def get_note(
    note_id: UUID,
    auth: AuthUser = Depends(current_user),
    db: Database = Depends(get_db),
) -> dict:
    async with db.tx(auth.id) as conn:
        row = await repo.get_note(conn, note_id)
    if row is None:
        raise NotFound("笔记不存在")
    return row


@router.get("/notes/{note_id}/backlinks")
async def list_backlinks(
    note_id: UUID,
    auth: AuthUser = Depends(current_user),
    db: Database = Depends(get_db),
    limit: int = Query(default=20, ge=1, le=100),
) -> dict:
    """谁在正文里链到了这一篇（反向链接）。

    先确认目标笔记存在：不存在时返回空列表，会让人以为「没人引用」，
    而真实原因是 id 已经删了。
    """
    async with db.tx(auth.id) as conn:
        if await repo.get_note(conn, note_id) is None:
            raise NotFound("笔记不存在")
        rows = await repo.list_backlinks(conn, note_id, limit=limit)
    return {"items": rows, "total": len(rows)}


@router.patch("/notes/{note_id}")
async def update_note(
    note_id: UUID,
    body: NoteUpdateIn,
    auth: AuthUser = Depends(current_user),
    db: Database = Depends(get_db),
) -> dict:
    if body.bodyHtml is not None:
        _check_body(body.bodyHtml)

    # Pydantic 分不清「没传 notebookId」和「传了 null」，要靠字段集合判断：
    # 前者是"不改笔记本"，后者在旧客户端里是"移到未分类"。
    # 未分类入口已经删掉，这里把 null 兜底到第一本——旧版 APK 点「未分类」时
    # 笔记会落到收件箱而不是变成谁都看不见的孤儿。
    moved = "notebookId" in body.model_fields_set

    async with db.tx(auth.id) as conn:
        if moved:
            notebook_id = body.notebookId or await repo.default_notebook_id(conn, user_id=auth.id)
            await _ensure_notebook(conn, notebook_id)
        else:
            notebook_id = None
        row = await repo.update_note(
            conn,
            note_id,
            title=_clean_title(body.title) if body.title is not None else None,
            body_html=body.bodyHtml,
            notebook_id=notebook_id,
            move_notebook=moved,
            pinned=body.pinned,
            tags=_clean_tags(body.tags),
            content_version=body.contentVersion,
        )
        if row is None:
            current = await repo.get_note(conn, note_id)
            if current is None:
                raise NotFound("笔记不存在")
            raise VersionConflict(
                "这篇笔记已在别处更新，当前内容未保存",
                detail={
                    "contentVersion": current["contentVersion"],
                    "updatedAt": current["updatedAt"],
                    "title": current["title"],
                    "bodyHtml": current["bodyHtml"],
                },
            )
    return row


@router.delete("/notes/{note_id}")
async def delete_note(
    note_id: UUID,
    auth: AuthUser = Depends(current_user),
    db: Database = Depends(get_db),
    purge: bool = False,
) -> dict:
    """删除笔记。

    `purge=true` 是「建了又没写」的空笔记用的：软删只是为了保留撤回窗口，
    空记录进回收站没有意义，直接连版本一起清掉。两步都在同一事务里，
    且顺序必须是先软删再物理删——物理删的条件是 `deleted_at is not null`，
    这个条件正是防止本接口变成「绕过回收站删活笔记」的入口。
    """
    async with db.tx(auth.id) as conn:
        ok = await repo.soft_delete_note(conn, note_id)
        orphans: list[str] = []
        if ok and purge:
            await repo.purge_note(conn, note_id)
            orphans = await repo.sweep_orphan_images(conn)
    if not ok:
        raise NotFound("笔记不存在")
    _drop_files(orphans)
    return {"ok": True}


@router.get("/notes/{note_id}/revisions")
async def list_revisions(
    note_id: UUID,
    auth: AuthUser = Depends(current_user),
    db: Database = Depends(get_db),
    limit: int = Query(default=30, ge=1, le=100),
) -> dict:
    async with db.tx(auth.id) as conn:
        if await repo.get_note(conn, note_id) is None:
            raise NotFound("笔记不存在")
        rows = await repo.list_revisions(conn, note_id, limit=limit)
    return {"items": rows, "total": len(rows)}


@router.get("/notes/{note_id}/revisions/{revision_id}")
async def get_revision(
    note_id: UUID,
    revision_id: UUID,
    auth: AuthUser = Depends(current_user),
    db: Database = Depends(get_db),
) -> dict:
    async with db.tx(auth.id) as conn:
        row = await repo.get_revision(conn, revision_id)
    if row is None or row["noteId"] != note_id:
        raise NotFound("版本不存在")
    return row


@router.post("/notes/{note_id}/revisions/{revision_id}/restore")
async def restore_revision(
    note_id: UUID,
    revision_id: UUID,
    auth: AuthUser = Depends(current_user),
    db: Database = Depends(get_db),
) -> dict:
    """把某个历史版本写回正文（不删除历史，恢复本身也会产生新版本）。"""
    async with db.tx(auth.id) as conn:
        rev = await repo.get_revision(conn, revision_id)
        if rev is None or rev["noteId"] != note_id:
            raise NotFound("版本不存在")
        current = await repo.get_note(conn, note_id)
        if current is None:
            raise NotFound("笔记不存在")
        row = await repo.update_note(
            conn,
            note_id,
            title=rev["title"],
            body_html=rev["bodyHtml"],
            content_version=current["contentVersion"],
        )
        if row is None:
            raise VersionConflict("笔记已在别处更新，请刷新后再恢复版本")
    return row
