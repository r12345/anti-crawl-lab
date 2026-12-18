"""统一的 Item 结构：三条采集链路 + 滑块通道共用，落库/去重都只认 item_key。"""
from __future__ import annotations

SOURCES = ("gov_news", "novel", "cls_news", "captcha_gate")


def build_item(
    *,
    source: str,
    source_id: str | int,
    url: str,
    title: str,
    content: str,
    publish_time: str | None = None,
    extra: dict | None = None,
) -> dict:
    if source not in SOURCES:
        raise ValueError(f"unknown source: {source!r}")
    return {
        "source": source,
        "source_id": str(source_id),
        "url": url,
        "title": title,
        "content": content,
        "publish_time": publish_time,
        "extra": extra or {},
    }
