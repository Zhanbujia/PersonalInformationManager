"""笔记正文派生的纯函数：HTML → 纯文本 / 字数 / 摘要。

这些函数不碰数据库，但决定搜索命中、列表摘要和字数显示，
所以边界要比"能跑通"更严一点。重点盯三件事：

1. 去标签必须早于反转义（否则正文里的字面 `<script>` 会被当结构删掉）；
2. 块级结束标签要变成换行（否则整篇粘成一行，摘要与搜索都失真）；
3. 空正文不能算出非零字数，也不能产出 `None`。
"""

from __future__ import annotations

from app.api.notes import _clean_title
from app.repo.notes import html_to_text, text_stats


def test_blocks_become_newlines() -> None:
    html = "<h1>标题</h1><p>第一段</p><p>第二段</p><ul><li>甲</li><li>乙</li></ul>"
    assert html_to_text(html) == "标题\n第一段\n第二段\n甲\n乙"


def test_inline_tags_do_not_break_lines() -> None:
    html = "<p>前<strong>中</strong>后</p>"
    assert html_to_text(html) == "前中后"


def test_br_becomes_single_newline() -> None:
    assert html_to_text("<p>一<br>二<br/>三</p>") == "一\n二\n三"


def test_escaped_markup_is_kept_as_text() -> None:
    """字面量 `&lt;script&gt;` 是用户写的字，不是标签。"""
    assert html_to_text("<p>示例 &lt;script&gt; 不该消失</p>") == "示例 <script> 不该消失"


def test_ampersand_and_quotes_unescaped() -> None:
    assert html_to_text("<p>a &amp; b &quot;c&quot;</p>") == 'a & b "c"'


def test_empty_and_whitespace_only() -> None:
    assert html_to_text("") == ""
    assert html_to_text("<p>   </p>") == ""
    stats = text_stats("")
    assert stats["body_text"] == ""
    assert stats["excerpt"] == ""
    assert stats["word_count"] == 0
    # 空正文不跑分词，省一次 jieba 冷启动
    assert stats["search_text"] == ""


def test_word_count_ignores_whitespace() -> None:
    # 中文按字符、英文按字符，空白全不计
    stats = text_stats("<p>abc 中文</p>")
    assert stats["word_count"] == 5


def test_excerpt_is_flattened_and_bounded() -> None:
    long_text = "字" * 400
    stats = text_stats(f"<p>{long_text}</p>")
    assert len(stats["excerpt"]) == 140
    assert "\n" not in stats["excerpt"]
    assert stats["word_count"] == 400


def test_excerpt_collapses_inner_newlines() -> None:
    stats = text_stats("<p>第一行</p><p>第二行</p>")
    assert stats["excerpt"] == "第一行 第二行"


def test_search_text_is_segmented() -> None:
    """分词结果用于全文索引，至少要包含原词。"""
    stats = text_stats("<p>项目复盘</p>")
    assert "复盘" in stats["search_text"]


def test_blank_lines_are_collapsed() -> None:
    """连续空段落不保留三段以上，避免摘要里出现大段空白。"""
    assert html_to_text("<p>a</p><p></p><p></p><p></p><p>b</p>") == "a\n\nb"


def test_title_trimmed_and_capped() -> None:
    assert _clean_title("  标题  ") == "标题"
    assert _clean_title(None) == ""
    assert len(_clean_title("长" * 260)) == 200
