"""解析与清洗的单元测试。"""
import pytest

from crawler.parsers import clean_text, parse_publish_time, parse_source, parse_views, restore_spans

SPAN_MAP = {
    "s0": "6", "s1": "9", "s2": "2", "s3": "7", "s4": "0",
    "s5": "4", "s6": "8", "s7": "1", "s8": "5", "s9": "3",
}


def _spans(digits: str) -> str:
    inv = {v: k for k, v in SPAN_MAP.items()}
    return "".join(f'<span class="d" data-k="{inv[d]}"></span>' for d in digits)


def test_restore_spans_basic():
    frag = (
        '<div class="article-meta"><span class="source">来源：区住建局</span>'
        f'<span class="publish">发布时间：{_spans("2026")}-{_spans("11")}-{_spans("03")} '
        f'{_spans("09")}:{_spans("12")}</span>'
        f'<span class="views">浏览量：{_spans("1234")}</span></div>'
    )
    text = restore_spans(frag, SPAN_MAP)
    assert "发布时间：2026-11-03 09:12" in text
    assert "浏览量：1234" in text
    assert parse_publish_time(text) == "2026-11-03 09:12"
    assert parse_views(text) == 1234


def test_restore_spans_tolerates_extra_attributes_and_whitespace():
    frag = '<p>共 <span data-k="s9" class="d  highlight"></span> 项</p>'
    assert restore_spans(frag, SPAN_MAP) == "共 3 项"


def test_restore_spans_raises_on_unknown_key():
    with pytest.raises(KeyError):
        restore_spans('<span class="d" data-k="zz"></span>', SPAN_MAP)


def test_restore_spans_empty():
    assert restore_spans("", SPAN_MAP) == ""


def test_clean_text():
    raw = "标题\u200b\ufeff\n\n\u3000正文  a\t\tb\xa0\n \n第二段"
    assert clean_text(raw) == "标题\n正文 a b\n第二段"
    assert clean_text(None) == ""


@pytest.mark.parametrize(
    "raw,expect",
    [
        ("发布时间：2026-11-03 09:12", "2026-11-03 09:12"),
        ("发布时间：2026年1月5日 9:07", "2026-01-05 09:07"),
        ("发布时间：2026/1/5", "2026-01-05 00:00"),
        ("没有时间", None),
    ],
)
def test_parse_publish_time(raw, expect):
    assert parse_publish_time(raw) == expect


def test_parse_source_and_views_missing():
    assert parse_source("来源：高新区发布时间：2026-01-01 00:00") == "高新区"
    assert parse_source("随便一段文本") is None
    assert parse_views("浏览量：") is None
