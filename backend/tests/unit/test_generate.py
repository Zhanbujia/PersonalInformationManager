"""问一句「生成文档/思维导图」的纯函数单测：大纲解析、XMind 打包、源文拼接。"""

from __future__ import annotations

import io
import json
import zipfile

import pytest

from app.agents.ask.generate import (
    GenerateError,
    KINDS,
    build_xmind,
    compose_source_text,
    default_title,
    outline_to_markdown,
    parse_outline,
    safe_file_name,
    strip_wrapping,
    write_with_llm,
)


def test_parse_bullet_outline():
    md = """- 劳动合同
  - 合同期限
    - 三年，试用期六个月
  - 薪酬
    - 月薪 12000 元 [1]
- 补充说明"""
    root = parse_outline(md)
    assert root.text == "劳动合同"
    assert [c.text for c in root.children] == ["合同期限", "薪酬", "补充说明"]
    assert root.children[1].children[0].text == "月薪 12000 元"  # 角标被清掉
    assert root.count() == 6


def test_parse_headings_and_bullets_mixed():
    md = """```markdown
# 项目周报
## 进展
- 完成 **登录** 模块
    - 联调通过
## 风险
- 人手不足
```"""
    root = parse_outline(md)
    assert root.text == "项目周报"
    assert [c.text for c in root.children] == ["进展", "风险"]
    assert root.children[0].children[0].text == "完成 登录 模块"
    assert root.children[0].children[0].children[0].text == "联调通过"


def test_parse_empty_uses_fallback():
    assert parse_outline("", fallback_root="空").text == "空"


def test_outline_roundtrip_markdown():
    root = parse_outline("- A\n  - B\n    - C\n  - D")
    assert outline_to_markdown(root) == "- A\n  - B\n    - C\n  - D"


def test_build_xmind_structure():
    root = parse_outline("- 中心\n  - 分支一\n    - 细节\n  - 分支二")
    data = build_xmind(root, "测试导图")
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        names = set(z.namelist())
        assert {"content.json", "metadata.json", "manifest.json"} <= names
        content = json.loads(z.read("content.json"))
    sheet = content[0]
    assert sheet["title"] == "测试导图"
    rt = sheet["rootTopic"]
    assert rt["title"] == "中心"
    attached = rt["children"]["attached"]
    assert [t["title"] for t in attached] == ["分支一", "分支二"]
    assert attached[0]["children"]["attached"][0]["title"] == "细节"
    assert "children" not in attached[1]


def test_compose_source_truncates_by_share():
    sources = [
        {"title": "甲", "body_md": "开头" + "甲" * 10_000 + "结尾"},
        {"title": "乙", "body_md": "短文"},
    ]
    text, truncated = compose_source_text(sources, budget=4_000)
    assert truncated
    assert "《甲》" in text and "《乙》" in text
    assert "开头" in text and "结尾" in text  # 首尾都保留
    assert len(text) < 6_000


def test_titles_and_file_names():
    assert default_title("explain", [{"title": "合同.pdf"}]) == "合同·说明"
    assert default_title("mindmap", [{"title": "A"}, {"title": "B"}]) == "A等2份资料·思维导图"
    assert safe_file_name('a/b:c*"d', ".md") == "a_b_c_d.md"
    assert safe_file_name("...", ".xmind") == "拾穗生成.xmind"


def test_strip_wrapping():
    assert strip_wrapping("```markdown\n# 标题\n正文\n```") == "# 标题\n正文"
    assert strip_wrapping("# 标题") == "# 标题"


class _FakeLLM:
    def __init__(self, text: str) -> None:
        self.text = text
        self.seen = None

    async def ainvoke(self, messages):  # noqa: ANN001
        from langchain_core.messages import AIMessage

        self.seen = messages
        return AIMessage(content=self.text, usage_metadata={"input_tokens": 10, "output_tokens": 5, "total_tokens": 15})


async def test_write_with_llm_passes_requirements():
    llm = _FakeLLM("# 说明\n内容")
    text, usage = await write_with_llm(
        llm, kind="interpret", title="T", instructions="面向新人", source_text="原文"
    )
    assert text == "# 说明\n内容"
    assert usage["output_tokens"] == 5
    prompt = llm.seen[1].content
    assert "面向新人" in prompt and "原文" in prompt and "深度解读" in prompt


def test_kinds_have_extensions():
    assert KINDS["mindmap"].ext == ".xmind"
    assert all(k.ext in (".md", ".xmind") for k in KINDS.values())


def test_generate_error_is_exception():
    with pytest.raises(GenerateError):
        raise GenerateError("x")
