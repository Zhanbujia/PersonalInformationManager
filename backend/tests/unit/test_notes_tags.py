"""标签清洗：服务端是标签唯一的归一化入口。

前端也会做一次 trim，但接口、未来的批量操作、导入都可能绕过前端，
所以这些规则必须在这里锁住。
"""

from app.api.notes import MAX_TAG_LEN, MAX_TAGS, _clean_tags


def test_none_means_do_not_touch():
    # PATCH 里「没传 tags」和「传了空数组」是两件事：前者不改，后者清空
    assert _clean_tags(None) is None


def test_empty_list_clears():
    assert _clean_tags([]) == []


def test_strips_hash_and_spaces():
    assert _clean_tags(["  #读书 ", "项目 A", "#"]) == ["读书", "项目 A"]


def test_dedupes_case_insensitively_keeping_first_spelling():
    assert _clean_tags(["Read", "read", "READ", "其他"]) == ["Read", "其他"]


def test_drops_blank_entries():
    assert _clean_tags(["", "   ", "#"]) == []


def test_truncates_long_tag():
    out = _clean_tags(["x" * 50])
    assert len(out[0]) == MAX_TAG_LEN


def test_caps_tag_count():
    out = _clean_tags([f"t{i}" for i in range(MAX_TAGS + 5)])
    assert len(out) == MAX_TAGS
    assert out[0] == "t0"
