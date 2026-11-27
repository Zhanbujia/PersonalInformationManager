"""问一句：根据资料库文件生成文档 / 思维导图，并把结果存回资料库。

为什么做成"问答 Agent 的一个工具"，而不是单独一个页面：

- 用户的说法是自然语言（"把那份合同整理成说明""给我画个导图"），
  找文件、确认是哪份、决定生成什么，本来就是问答 Agent 擅长的；
- 真正的写作交给**独立的一次长输出调用**（`Models.writer`）：
  问答模型的超时和输出上限是按"简短回答"配的，直接让它写长文会被截断；
  写作调用在工具内部完成，产出不经过问答上下文，不会撑爆问答的 token 预算。

落库方式与"上传文件"完全一致：存一个真实文件（.md / .xmind）+ 一条 `kind='file'` 记录
+ 同事务投递 ingest 任务。正文直接写进 `body_md`，入库流水线会跳过抽取，
从规范化开始做分析、切片、向量化——生成的文档马上就能被检索、被问答引用。
"""

from __future__ import annotations

import hashlib
import io
import json
import logging
import re
import uuid
import zipfile
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any
from uuid import UUID

from langchain_core.messages import HumanMessage, SystemMessage

from app.config import settings
from app.infra.filestore import FileStore
from app.infra.textproc import segment, truncate_for_analysis
from app.repo import infra as infra_repo
from app.repo import records as records_repo

logger = logging.getLogger(__name__)

# 生成物统一放这个顶层分类（源文件不在同一分类时）
GENERATED_COLLECTION = "拾穗生成"
SOURCE_CHANNEL = "ai"

# --------------------------------------------------------------------------- #
# 生成类型
# --------------------------------------------------------------------------- #


@dataclass(frozen=True)
class KindSpec:
    label: str  # 给用户看的类型名，也用作默认标题后缀
    ext: str
    brief: str  # 写作要求


KINDS: dict[str, KindSpec] = {
    "explain": KindSpec(
        "说明",
        ".md",
        "写一份**说明文档**，帮读者快速弄清这份资料：\n"
        "1. 开头用 3~5 句话的「概述」说清它是什么、讲什么、给谁用；\n"
        "2. 「结构与内容」按原文的章节/模块逐一说明，每部分写清要点；\n"
        "3. 「关键信息」列出数字、日期、人物、条款、结论等硬信息；\n"
        "4. 如有需要注意的事项、风险或待办，单列一节。",
    ),
    "interpret": KindSpec(
        "解读",
        ".md",
        "写一份**深度解读**，帮读者真正理解这份资料：\n"
        "1. 「核心观点」用自己的话讲清主旨与论证逻辑；\n"
        "2. 「概念解释」把专业术语、缩写、难懂的段落逐个解释清楚，必要时举例；\n"
        "3. 「重点与难点」指出最值得注意的地方，说明为什么重要；\n"
        "4. 最后给出「常见疑问」3~6 个问答。",
    ),
    "summary": KindSpec(
        "总结",
        ".md",
        "写一份**总结**：先用一段话给出结论，再分点列出要点，最后列出可执行的后续事项（如有）。"
        "多份资料时要做对比与归纳，指出共同点和分歧。",
    ),
    "custom": KindSpec(
        "文档",
        ".md",
        "按用户的具体要求写作。",
    ),
    "mindmap": KindSpec(
        "思维导图",
        ".xmind",
        "",  # 导图有专门的提示词
    ),
}

WRITER_SYSTEM = """你是一名严谨的中文文档写作者。你要根据用户提供的资料原文写一份新文档。

铁律：
1. 只依据给出的资料写，不要编造资料里没有的事实、数字、日期；资料没说清的地方写"原文未说明"。
2. 可以解释概念、梳理结构、补充通用背景知识，但必须和资料内容区分开，通用知识前加"（补充）"。
3. 输出 Markdown 正文，从一级标题开始；不要输出"好的""以下是"之类的开场白，不要用代码块包裹全文。
4. 使用简体中文，语言平实，层次清楚。"""

MINDMAP_SYSTEM = """你是一名擅长结构化梳理的助手。你要把用户提供的资料整理成一张思维导图。

输出要求（严格遵守）：
1. 只输出一个 Markdown 缩进列表，不要任何解释、标题或代码块。
2. 第一行是中心主题：`- 中心主题`。
3. 之后每一层用两个空格缩进，例如：
- 中心主题
  - 一级分支
    - 二级要点
      - 三级细节
4. 一级分支 4~8 个，层级不超过 4 层，节点总数不超过 120 个。
5. 每个节点是短语，不超过 30 个字；数字、日期、名称等关键信息要保留在节点里。
6. 只依据资料内容，不要编造。"""


# --------------------------------------------------------------------------- #
# 大纲 → 树
# --------------------------------------------------------------------------- #


@dataclass
class OutlineNode:
    text: str
    children: list[OutlineNode] = field(default_factory=list)

    def count(self) -> int:
        return 1 + sum(c.count() for c in self.children)


_HEADING = re.compile(r"^(#{1,6})\s+(.*)$")
_BULLET = re.compile(r"^([ \t]*)(?:[-*+]|\d+[.)、])\s+(.*)$")
_CITE = re.compile(r"\[\d{1,2}\]")
_EMPH = re.compile(r"(\*\*|__|`)")

MAX_NODES = 300
MAX_NODE_CHARS = 120


def _clean_node(text: str) -> str:
    text = _CITE.sub("", text)
    text = _EMPH.sub("", text)
    text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text)  # 链接只留文字
    text = text.strip().rstrip("：:").strip()
    return text[:MAX_NODE_CHARS]


def parse_outline(md: str, fallback_root: str = "思维导图") -> OutlineNode:
    """把模型给的 Markdown 大纲（标题和/或缩进列表）解析成一棵树。

    模型偶尔不守格式（混用标题和列表、用 4 空格或 tab 缩进、加代码块），
    这里都兼容：标题按 # 数定层级，列表在"最近一个标题"之下按缩进定层级。
    """
    entries: list[tuple[int, str]] = []
    head_level = -1
    indent_unit = 0
    for raw in (md or "").splitlines():
        line = raw.rstrip()
        if not line.strip() or line.strip().startswith("```"):
            continue
        m = _HEADING.match(line.strip())
        if m:
            head_level = len(m.group(1)) - 1
            text = _clean_node(m.group(2))
            if text:
                entries.append((head_level, text))
            continue
        m = _BULLET.match(line.expandtabs(4))
        if m:
            spaces = len(m.group(1))
            if spaces and not indent_unit:
                indent_unit = 4 if spaces % 4 == 0 and spaces >= 4 else 2
            depth = spaces // (indent_unit or 2)
            text = _clean_node(m.group(2))
            if text:
                entries.append((head_level + 1 + depth, text))
            continue
        # 普通段落：挂在当前标题下当一个节点
        text = _clean_node(line)
        if text and entries:
            entries.append((head_level + 1, text))

    if not entries:
        return OutlineNode(fallback_root)

    root_level, root_text = entries[0]
    root = OutlineNode(root_text)
    stack: list[tuple[int, OutlineNode]] = [(root_level, root)]
    total = 1
    for level, text in entries[1:]:
        if total >= MAX_NODES:
            break
        # 与根同级或更高的节点都当作根的直接子节点
        level = max(level, root_level + 1)
        while stack and stack[-1][0] >= level:
            stack.pop()
        parent = stack[-1][1] if stack else root
        node = OutlineNode(text)
        parent.children.append(node)
        stack.append((level, node))
        total += 1
    return root


def outline_to_markdown(root: OutlineNode) -> str:
    """树 → 缩进列表。作为导图记录的正文，供全文检索与问答引用。"""
    lines: list[str] = []

    def walk(n: OutlineNode, depth: int) -> None:
        lines.append(f"{'  ' * depth}- {n.text}")
        for c in n.children:
            walk(c, depth + 1)

    walk(root, 0)
    return "\n".join(lines)


def build_xmind(root: OutlineNode, sheet_title: str) -> bytes:
    """生成 XMind（Zen / 2020+）格式文件：zip 内含 content.json / metadata.json / manifest.json。

    App 内的导图查看器读的就是 content.json，桌面 XMind 也能直接打开继续编辑。
    """

    def topic(n: OutlineNode, is_root: bool = False) -> dict[str, Any]:
        t: dict[str, Any] = {"id": uuid.uuid4().hex, "class": "topic", "title": n.text}
        if is_root:
            t["structureClass"] = "org.xmind.ui.map.unbalanced"
        if n.children:
            t["children"] = {"attached": [topic(c) for c in n.children]}
        return t

    content = [
        {
            "id": uuid.uuid4().hex,
            "class": "sheet",
            "title": sheet_title[:80] or root.text,
            "rootTopic": topic(root, is_root=True),
            "topicPositioning": "fixed",
        }
    ]
    metadata = {"creator": {"name": "拾穗", "version": "1.0"}}
    manifest = {"file-entries": {"content.json": {}, "metadata.json": {}}}

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("content.json", json.dumps(content, ensure_ascii=False))
        z.writestr("metadata.json", json.dumps(metadata, ensure_ascii=False))
        z.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False))
    return buf.getvalue()


# --------------------------------------------------------------------------- #
# 取源文件 → 写作 → 存库
# --------------------------------------------------------------------------- #


class GenerateError(Exception):
    """可以原样告诉模型（并由模型转述给用户）的失败原因。"""


async def load_sources(conn, item_ids: list[UUID]) -> list[dict]:
    """按顺序取源记录全文。RLS 保证只能拿到当前用户自己的记录。"""
    out: list[dict] = []
    for iid in item_ids:
        item = await records_repo.get_item(conn, iid)
        if not item:
            raise GenerateError(f"没有找到记录 {iid}（可能已删除，或 id 不对，请用检索结果里的 id）")
        body = (item.get("body_md") or "").strip()
        if not body:
            reason = item.get("parse_error") or (
                "还在解析中，请稍后再试" if item.get("analysis_status") in ("pending", "running") else "没有可读的文字内容"
            )
            raise GenerateError(f"《{item.get('title') or item.get('file_name') or '这份资料'}》{reason}")
        out.append(item)
    return out


def compose_source_text(sources: list[dict], budget: int) -> tuple[str, bool]:
    """把多份资料拼成写作输入。总预算按份均分，超长的取首尾（保留开头结构和结尾结论）。"""
    per = max(2_000, budget // max(1, len(sources)))
    parts: list[str] = []
    truncated = False
    for i, s in enumerate(sources, 1):
        body = s["body_md"].strip()
        if len(body) > per:
            truncated = True
            body = truncate_for_analysis(body, int(per * 0.7), int(per * 0.3))
        name = s.get("title") or s.get("file_name") or f"资料{i}"
        parts.append(f"===== 资料 {i}：《{name}》 =====\n{body}")
    return "\n\n".join(parts), truncated


def strip_wrapping(text: str) -> str:
    """去掉模型偶尔包在最外层的 ```markdown 代码块。"""
    t = (text or "").strip()
    m = re.match(r"^```[a-zA-Z]*\n(.*)\n```$", t, re.S)
    return m.group(1).strip() if m else t


def _message_text(msg: Any) -> str:
    content = getattr(msg, "content", msg)
    if isinstance(content, list):
        return "".join(b.get("text", "") for b in content if isinstance(b, dict))
    return str(content or "")


async def write_with_llm(llm, *, kind: str, title: str, instructions: str, source_text: str) -> tuple[str, dict]:
    """一次写作调用。返回 (正文, usage)。"""
    spec = KINDS[kind]
    system = MINDMAP_SYSTEM if kind == "mindmap" else WRITER_SYSTEM
    req = [f"文档标题：{title}"]
    if spec.brief:
        req.append(f"写作要求：\n{spec.brief}")
    if instructions:
        req.append(f"用户的额外要求（优先满足）：\n{instructions}")
    req.append(f"以下是资料原文：\n\n{source_text}")
    msg = await llm.ainvoke([SystemMessage(content=system), HumanMessage(content="\n\n".join(req))])
    usage = getattr(msg, "usage_metadata", None) or {}
    return strip_wrapping(_message_text(msg)), usage


def default_title(kind: str, sources: list[dict]) -> str:
    spec = KINDS[kind]
    first = sources[0].get("title") or sources[0].get("file_name") or "资料"
    first = re.sub(r"\.[A-Za-z0-9]{1,6}$", "", first)
    suffix = f"等{len(sources)}份资料" if len(sources) > 1 else ""
    return f"{first}{suffix}·{spec.label}"[:120]


_BAD_FS = re.compile(r'[\\/:*?"<>|\r\n\t]+')


def safe_file_name(title: str, ext: str) -> str:
    base = _BAD_FS.sub("_", title).strip(" ._") or "拾穗生成"
    return f"{base[:80]}{ext}"


async def ensure_generated_collection(conn, user_id: UUID) -> str:
    cur = await conn.execute(
        "select id from collections where parent_id is null and lower(name) = lower(%s)",
        (GENERATED_COLLECTION,),
    )
    row = await cur.fetchone()
    if row:
        return str(row["id"])
    await conn.execute(
        "insert into collections (user_id, name, parent_id) values (%s, %s, null) on conflict do nothing",
        (str(user_id), GENERATED_COLLECTION),
    )
    cur = await conn.execute(
        "select id from collections where parent_id is null and lower(name) = lower(%s)",
        (GENERATED_COLLECTION,),
    )
    return str((await cur.fetchone())["id"])


def _target_collection(sources: list[dict]) -> str | None:
    """源文件都在同一个分类里就放回那个分类，否则放「拾穗生成」。"""
    cids = {str(s["collection_id"]) if s.get("collection_id") else None for s in sources}
    if len(cids) == 1:
        only = next(iter(cids))
        if only:
            return only
    return None


def source_footer(sources: list[dict]) -> str:
    names = "、".join(f"《{s.get('title') or s.get('file_name') or '资料'}》" for s in sources)
    stamp = datetime.now().strftime("%Y-%m-%d %H:%M")
    return f"\n\n---\n\n> 由拾穗根据 {names} 生成于 {stamp}，内容请以原文为准。"


async def save_generated(
    db,
    user_id: UUID,
    *,
    kind: str,
    title: str,
    body_md: str,
    file_bytes: bytes,
    sources: list[dict],
) -> dict:
    """存文件 + 建记录 + 投递入库任务（同一事务）。返回给前端的 artifact 描述。"""
    spec = KINDS[kind]
    store = FileStore()
    key = store.new_key(user_id, spec.ext)
    path = store.prepare(key)
    path.write_bytes(file_bytes)
    digest = hashlib.sha256(file_bytes).hexdigest()
    file_name = safe_file_name(title, spec.ext)
    mime = "text/markdown" if spec.ext == ".md" else "application/vnd.xmind.workbook"
    source_ids = [str(s["id"]) for s in sources]
    try:
        async with db.tx(user_id) as conn:
            cid = _target_collection(sources) or await ensure_generated_collection(conn, user_id)
            created, duplicate = await records_repo.create_item(
                conn,
                user_id=user_id,
                kind="file",
                raw_input=body_md,
                body_md=body_md,
                content_hash=digest,
                search_text=segment(body_md),
                source_channel=SOURCE_CHANNEL,
                source_url=None,
                title=title,
                title_pinned=True,
                file_name=file_name,
                mime_type=mime,
                file_size=len(file_bytes),
                file_ext=spec.ext,
                storage_key=key,
                collection_id=cid,
            )
            if duplicate is not None:
                raise GenerateError("同样内容的文档已经在资料库里了")
            assert created is not None
            await conn.execute(
                "update items set tags = %s where id = %s",
                (["拾穗生成", spec.label], str(created["id"])),
            )
            await infra_repo.enqueue(
                conn,
                kind="ingest",
                payload={"itemId": str(created["id"]), "userId": str(user_id)},
            )
            cur = await conn.execute("select name from collections where id = %s", (cid,))
            crow = await cur.fetchone()
    except Exception:
        store.remove(key)
        raise
    return {
        "itemId": str(created["id"]),
        "kind": kind,
        "kindLabel": spec.label,
        "title": title,
        "fileName": file_name,
        "fileExt": spec.ext,
        "fileSize": len(file_bytes),
        "collectionId": cid,
        "collectionName": crow["name"] if crow else None,
        "sourceIds": source_ids,
        "sourceTitles": [s.get("title") or s.get("file_name") or "资料" for s in sources],
    }


async def generate_artifact(
    *,
    db,
    llm,
    user_id: UUID,
    item_ids: list[UUID],
    kind: str,
    title: str | None,
    instructions: str,
) -> tuple[dict, dict]:
    """完整流程。返回 (artifact, usage)。失败抛 GenerateError。"""
    if kind not in KINDS:
        raise GenerateError(f"不支持的生成类型 {kind}，可选：{'/'.join(KINDS)}")
    if not item_ids:
        raise GenerateError("没有指定源文件。请先用 find_library_files 或 search_records 找到文件 id")
    async with db.tx(user_id) as conn:
        sources = await load_sources(conn, item_ids)

    source_text, _truncated = compose_source_text(sources, settings.gen_source_chars)
    final_title = (title or "").strip()[:120] or default_title(kind, sources)
    text, usage = await write_with_llm(
        llm, kind=kind, title=final_title, instructions=instructions, source_text=source_text
    )
    if len(text.strip()) < 20:
        raise GenerateError("模型没有写出有效内容，请换个说法再试一次")

    if kind == "mindmap":
        root = parse_outline(text, fallback_root=final_title)
        if root.count() < 3:
            raise GenerateError("没能整理出导图结构，请换个说法再试一次")
        file_bytes = build_xmind(root, final_title)
        body_md = f"# {final_title}\n\n{outline_to_markdown(root)}{source_footer(sources)}"
    else:
        if not text.lstrip().startswith("#"):
            text = f"# {final_title}\n\n{text}"
        body_md = text + source_footer(sources)
        file_bytes = body_md.encode("utf-8")

    artifact = await save_generated(
        db,
        user_id,
        kind=kind,
        title=final_title,
        body_md=body_md,
        file_bytes=file_bytes,
        sources=sources,
    )
    artifact["preview"] = re.sub(r"\s+", " ", re.sub(r"[#>*`-]", " ", body_md))[:160].strip()
    return artifact, usage
