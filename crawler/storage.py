"""统一落库：默认 JSONL（零依赖、便于核对），可选 MongoDB（配置 MONGO_URI 后启用）。

去重键 item_key = sha1(f"{source}:{source_id}")，与存储介质无关：
JSONL 启动时把已落库的 key 读回内存实现「断点续爬不重复」，MongoDB 侧用唯一索引兜底。
"""
from __future__ import annotations

import hashlib
import json
import threading
from collections import defaultdict
from pathlib import Path


def make_item_key(source: str, source_id: str) -> str:
    return hashlib.sha1(f"{source}:{source_id}".encode("utf-8")).hexdigest()


class JsonlStore:
    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()

    def load_items(self) -> list[dict]:
        if not self.path.exists():
            return []
        items: list[dict] = []
        with open(self.path, "r", encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    items.append(json.loads(line))
                except json.JSONDecodeError:
                    continue  # 跳过写坏的行，不阻断续爬
        return items

    def load_keys(self) -> set[str]:
        return {it["item_key"] for it in self.load_items() if it.get("item_key")}

    def append(self, item: dict) -> None:
        line = json.dumps(item, ensure_ascii=False)
        with self._lock:
            with open(self.path, "a", encoding="utf-8", newline="\n") as fh:
                fh.write(line + "\n")


class MongoStore:
    """MongoDB 落库：按 item_key 幂等 upsert，重复跑不会产生重复文档。"""

    def __init__(self, uri: str, db: str = "anti_crawl_lab", collection: str = "items") -> None:
        import pymongo

        self.client = pymongo.MongoClient(uri, serverSelectionTimeoutMS=3000)
        self.col = self.client[db][collection]
        self.col.create_index("item_key", unique=True)

    def upsert(self, item: dict) -> None:
        self.col.replace_one({"item_key": item["item_key"]}, item, upsert=True)

    def close(self) -> None:
        self.client.close()


def summarize(path: str | Path) -> dict:
    """对落库结果做汇总：按来源统计条数、去重后条数、正文字数。"""
    store = JsonlStore(path)
    items = store.load_items()
    by_source: dict[str, dict] = defaultdict(lambda: {"count": 0, "chars": 0})
    keys = set()
    for it in items:
        src = it.get("source", "unknown")
        by_source[src]["count"] += 1
        by_source[src]["chars"] += len(it.get("content") or "")
        keys.add(it.get("item_key"))
    return {
        "file": str(path),
        "total": len(items),
        "unique": len(keys),
        "by_source": {
            src: {
                "count": st["count"],
                "avg_chars": round(st["chars"] / st["count"], 1) if st["count"] else 0,
            }
            for src, st in sorted(by_source.items())
        },
    }
