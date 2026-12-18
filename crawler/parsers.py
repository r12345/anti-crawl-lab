"""解析与清洗工具：占位 span 还原、正文清洗、发布时间抽取。"""
from __future__ import annotations

import re

from lxml import html as lxml_html

_ZW_CHARS = dict.fromkeys(map(ord, "\u200b\u200c\u200d\ufeff"), None)
_SPACE_RE = re.compile(r"[ \t]+")
_PUBLISH_RE = re.compile(r"发布时间：\s*(\d{4})[-/年](\d{1,2})[-/月](\d{1,2})日?(?:\s*(\d{1,2}):(\d{2}))?")
_VIEWS_RE = re.compile(r"浏览量：\s*(\d+)")
_SOURCE_RE = re.compile(r"来源：\s*(.+?)\s*发布时间")


def restore_spans(fragment: str, mapping: dict[str, str]) -> str:
    """把 <span class="d" data-k="xx"></span> 占位节点按站点映射表还原成真实字符。

    用 lxml 解析而不是字符串替换：真实页面里占位节点可能带额外属性、嵌套或换行。
    """
    if not fragment:
        return ""
    root = lxml_html.fragment_fromstring(fragment, create_parent="div")
    for span in root.xpath('.//span[contains(concat(" ", normalize-space(@class), " "), " d ")]'):
        key = span.get("data-k", "")
        if key not in mapping:
            raise KeyError(f"unknown span key: {key!r}")
        span.text = mapping[key]
    return root.text_content()


def clean_text(text: str) -> str:
    """去零宽字符、全角空格，压空白，按行裁剪，丢弃空行。"""
    if not text:
        return ""
    text = text.translate(_ZW_CHARS).replace("\xa0", " ").replace("\u3000", " ")
    lines = []
    for raw in text.splitlines():
        line = _SPACE_RE.sub(" ", raw).strip()
        if line:
            lines.append(line)
    return "\n".join(lines)


def parse_publish_time(text: str) -> str | None:
    """从「发布时间：2026-11-03 09:12」这类文本里抽统一格式的时间。"""
    m = _PUBLISH_RE.search(text or "")
    if not m:
        return None
    y, mo, d, h, mi = m.groups()
    return f"{int(y):04d}-{int(mo):02d}-{int(d):02d} {int(h or 0):02d}:{int(mi or 0):02d}"


def parse_views(text: str) -> int | None:
    m = _VIEWS_RE.search(text or "")
    return int(m.group(1)) if m else None


def parse_source(text: str) -> str | None:
    m = _SOURCE_RE.search(text or "")
    return m.group(1).strip() if m else None
