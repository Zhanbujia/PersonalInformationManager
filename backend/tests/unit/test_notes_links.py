"""笔记互链与同级排序的纯逻辑。

这两块都依赖数据库才有完整效果，但**规则本身**是纯函数，值得单独钉住：
- 拖拽顺序里出现重复 id 会让 `with ordinality` 后写的序号覆盖前一个，
  用户看到的是「拖了没动」；
- 反向链接的匹配串一旦和前端写的 href 形态对不上，面板永远是空的，
  而且不会报错——这种静默失效只能靠测试守住。
"""

from uuid import uuid4

from app.repo.notes import MAX_ORDER_BATCH, backlink_pattern, normalize_notebook_order


def test_order_dedupes_and_keeps_first_occurrence():
    a, b, c = uuid4(), uuid4(), uuid4()
    assert normalize_notebook_order([a, b, a, c, b]) == [a, b, c]


def test_order_keeps_single_item():
    a = uuid4()
    assert normalize_notebook_order([a]) == [a]


def test_order_caps_batch_size():
    ids = [uuid4() for _ in range(MAX_ORDER_BATCH + 20)]
    assert len(normalize_notebook_order(ids)) == MAX_ORDER_BATCH


def test_order_of_empty_list_is_empty():
    # API 层据此报 400：空顺序等于「把树清空」，不是合法请求
    assert normalize_notebook_order([]) == []


def test_backlink_pattern_matches_href_in_body():
    """正文里的链接是 `/notebooks?note=<id>`（见前端 noteLink.ts）。"""
    nid = uuid4()
    html = f'<p>见 <a href="/notebooks?note={nid}">另一篇笔记</a> 里的结论。</p>'
    pattern = backlink_pattern(nid)
    assert pattern.startswith("%") and pattern.endswith("%")
    assert pattern.strip("%") in html


def test_backlink_pattern_does_not_match_other_note():
    nid, other = uuid4(), uuid4()
    html = f'<a href="/notebooks?note={other}">别的笔记</a>'
    assert backlink_pattern(nid).strip("%") not in html
