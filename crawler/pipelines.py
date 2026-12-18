"""Item Pipeline：校验清洗 -> 去重 -> 统一落库。

三条采集链路（Scrapy Spider）和滑块通道（直接调用 pipeline 函数）共用同一套管道逻辑，
新增数据源只需要加 Spider 与解析器，不改管道。
"""
from __future__ import annotations

import logging
import threading
from datetime import datetime, timezone

from scrapy.exceptions import DropItem

from crawler.parsers import clean_text
from crawler.storage import JsonlStore, MongoStore, make_item_key

logger = logging.getLogger(__name__)


class CleanPipeline:
    """必填字段校验 + 文本清洗 + 生成去重键与采集时间。"""

    REQUIRED = ("source", "source_id", "title", "content")

    def process_item(self, item, spider=None):
        item = dict(item)
        for field in self.REQUIRED:
            if not str(item.get(field) or "").strip():
                raise DropItem(f"missing field {field!r}: {item.get('url')}")
        item["title"] = clean_text(item["title"]).replace("\n", " ")
        item["content"] = clean_text(item["content"])
        item["item_key"] = make_item_key(item["source"], item["source_id"])
        item["crawled_at"] = datetime.now(timezone.utc).isoformat()
        return item


class DedupePipeline:
    """断点续爬去重：启动时读回已落库的 item_key；配置 REDIS_URL 时用 Redis SET 做全局去重。"""

    def __init__(self, store: JsonlStore, redis_url: str | None = None, redis_key: str = "crawl:seen"):
        self.seen = store.load_keys()
        self._lock = threading.Lock()
        self.redis = None
        self.redis_key = redis_key
        if redis_url:
            import redis

            self.redis = redis.Redis.from_url(redis_url, decode_responses=True)

    @classmethod
    def from_crawler(cls, crawler):
        store = JsonlStore(crawler.settings.get("DATA_FILE"))
        return cls(store, crawler.settings.get("REDIS_URL") or None)

    def process_item(self, item, spider=None):
        key = item["item_key"]
        if self.redis is not None:
            if not self.redis.sadd(self.redis_key, key):
                raise DropItem(f"duplicate(redis): {key}")
            return item
        with self._lock:
            if key in self.seen:
                raise DropItem(f"duplicate: {key}")
            self.seen.add(key)
        return item


class StoragePipeline:
    """统一落库：JSONL 必写；配置 MONGO_URI 后同时 upsert 到 MongoDB。"""

    def __init__(self, data_file: str, mongo_uri: str = "", mongo_db: str = "anti_crawl_lab"):
        self.store = JsonlStore(data_file)
        self.mongo = MongoStore(mongo_uri, mongo_db) if mongo_uri else None

    @classmethod
    def from_crawler(cls, crawler):
        return cls(
            crawler.settings.get("DATA_FILE"),
            crawler.settings.get("MONGO_URI") or "",
            crawler.settings.get("MONGO_DB", "anti_crawl_lab"),
        )

    def process_item(self, item, spider=None):
        self.store.append(item)
        if self.mongo is not None:
            self.mongo.upsert(item)
        return item

    def close_spider(self, spider=None):
        if self.mongo is not None:
            self.mongo.close()


def store_items_directly(items: list[dict], data_file: str, mongo_uri: str = "", mongo_db: str = "anti_crawl_lab") -> int:
    """给不走 Scrapy 的通道（如滑块验证通过后的取数）复用同一套清洗/去重/落库逻辑。"""
    pipe = [CleanPipeline(), DedupePipeline(JsonlStore(data_file)), StoragePipeline(data_file, mongo_uri, mongo_db)]
    stored = 0
    for raw in items:
        item = raw
        try:
            for stage in pipe:
                item = stage.process_item(item)
        except DropItem as exc:
            logger.info("drop item: %s", exc)
            continue
        stored += 1
    return stored
