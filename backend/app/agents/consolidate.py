"""分类整合：对该分类（含子孙）下的文件合成一份结构化知识综述。

与周报（digest）同源的思路——用结构化抽取拿稳定字段，正文走 markdown。
区别：这里是"按领域沉淀知识"，不是"按时间回顾"，所以产出是
核心主题 / 关键结论 / 待厘清问题 / 知识缺口，而非阶段回顾三件套。

硬约束（对齐 digest，防幻觉）：
- 综述只能基于真实文件内容，不得编造文件里没有的结论；
- 数字、事实都要能在给出的文件摘录里找到依据；
- 内容指纹（`src_hash`）记录底层文件集合，文件变动即标记过期。
"""

from __future__ import annotations

import hashlib
import logging
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from pydantic import BaseModel, Field

from app.config import settings
from app.infra.db import Database
from app.infra.tokens import count_tokens
from app.repo import infra as infra_repo
from app.repo import library as library_repo

logger = logging.getLogger(__name__)

CONSOLIDATE_VERSION = "consolidate.v1"

CONSOLIDATE_SYSTEM = """你是一个中文个人知识库整理助手。用户会给你一个"分类"下的若干文件标题与摘录，
你要把它们整合（synthesize）成一份结构化的领域知识综述，帮助用户在不必重读全部文件的情况下
把握这个领域的全貌。

必须遵守：

1. 综述只能基于给出的文件内容，**不得编造文件里没有的事实、数据或结论**。
2. 内容分四块，用 markdown 二级标题：
   ## 核心主题
   ## 关键结论
   ## 待厘清的问题
   ## 知识缺口
3. "核心主题"用 3-6 个短语/短句，概括这个分类主要在讲什么。
4. "关键结论"是文件中已经明确的要点（每条一句话，可多条）。
5. "待厘清的问题"是文件之间**互相矛盾、或都未说清**的点——如果看不出矛盾就直说"暂未发现明显冲突"。
6. "知识缺口"是综合这些文件后，你认为这个领域还**缺哪类信息**（只能基于已有内容推断，不要空谈）。
7. 语气平实，像帮同事做领域速览；不要用"恭喜""太棒了"这类客套。
8. 输出必须符合给定的 JSON 结构：`core_themes` 是主题短语数组，`markdown` 是综述正文。"""

CONSOLIDATE_SCHEMA_HINT = """最终必须**只输出一个 JSON 对象**，不要任何解释性文字，不要用 ``` 代码块包裹。
字段说明：
- core_themes: 字符串数组，3 到 6 个主题短语，每个不超过 12 字。
- markdown: 字符串，综述正文（markdown，含上述四个二级标题）。"""


class ConsolidationDraft(BaseModel):
    core_themes: list[str] = Field(description="3 到 6 个主题短语，每个不超过 12 字")
    markdown: str = Field(description="综述正文，markdown，含四个二级标题")


@dataclass
class ConsolidateContext:
    db: Database
    strong_llm: Any


def _files_block(files: list[dict]) -> str:
    if not files:
        return "（该分类下还没有文件）"
    parts = []
    for i, f in enumerate(files, 1):
        title = f.get("title") or f.get("file_name") or "（无标题）"
        excerpt = (f.get("excerpt") or "")[:400]
        summary = (f.get("summary") or "")
        block = f"[{i}] 标题：{title}\n"
        if summary:
            block += f"摘要：{summary}\n"
        block += f"摘录：{excerpt}\n"
        parts.append(block)
    return "\n---\n".join(parts)


def _src_hash(files: list[dict]) -> str:
    """内容指纹：文件 id + 分析版本，任一文件变动/重新分析都改变。"""
    h = hashlib.sha256()
    for f in sorted(files, key=lambda x: str(x["id"])):
        h.update(f"{f['id']}:{f.get('analysis_version', 0)}".encode())
    return h.hexdigest()


def _bind_structured(llm):
    method = settings.llm_structured_method
    try:
        return llm.with_structured_output(ConsolidationDraft, method=method)
    except TypeError:
        return llm.with_structured_output(ConsolidationDraft, method="function_calling")


async def consolidate_collection(
    ctx: ConsolidateContext, *, user_id: UUID, collection_id: UUID
) -> dict:
    """整合某分类（含子孙）下的文件，生成并缓存综述。返回完整结果字典。"""
    async with ctx.db.tx(user_id) as conn:
        descendants = await library_repo.descendant_ids(conn, collection_id)
        files = await library_repo.list_files_in_collections(conn, descendants, limit=300)

    if not files:
        content_md = (
            "## 核心主题\n\n（空）\n\n"
            "## 关键结论\n\n这个分类下还没有文件，先传几份资料再来整合。\n\n"
            "## 待厘清的问题\n\n暂无。\n\n"
            "## 知识缺口\n\n需要先有内容才能判断缺口。"
        )
        return {
            "contentMd": content_md,
            "coreThemes": [],
            "model": None,
            "srcHash": _src_hash([]),
            "fileCount": 0,
            "stale": False,
            "createdAt": None,
        }

    prompt = (
        f"## 该分类下的文件（共 {len(files)} 份）\n\n{_files_block(files)}\n\n"
        "请整合成一份领域知识综述。"
    )
    system = CONSOLIDATE_SYSTEM
    if settings.llm_structured_method == "json_mode":
        system = CONSOLIDATE_SYSTEM + "\n\n" + CONSOLIDATE_SCHEMA_HINT

    structured = _bind_structured(ctx.strong_llm)
    draft: ConsolidationDraft = await structured.ainvoke(
        [("system", system), ("user", prompt)]
    )

    content_md = draft.markdown
    src_hash = _src_hash(files)
    model = settings.strong_model

    tokens_in = count_tokens(system) + count_tokens(prompt)
    tokens_out = count_tokens(draft.model_dump_json())

    async with ctx.db.tx(user_id) as conn:
        saved = await library_repo.save_collection_summary(
            conn,
            user_id=user_id,
            collection_id=collection_id,
            content_md=content_md,
            model=model,
            src_hash=src_hash,
        )
        await infra_repo.record_usage(
            conn,
            user_id=user_id,
            path="consolidate",
            model=model,
            tokens_in=tokens_in,
            tokens_out=tokens_out,
        )

    logger.info("分类整合完成 collection=%s files=%s", collection_id, len(files))
    return {
        "contentMd": content_md,
        "coreThemes": draft.core_themes,
        "model": model,
        "srcHash": src_hash,
        "fileCount": len(files),
        "stale": False,
        "createdAt": saved["created_at"],
    }
