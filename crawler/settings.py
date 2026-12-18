"""Scrapy 全局配置。

注意：ROBOTSTXT_OBEY=False 仅因为目标是本地自建靶场（没有 robots.txt）。
真实项目里应先看 robots、控制速率、优先走官方 API / 开放数据。
"""
from __future__ import annotations

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

BOT_NAME = "crawler"

SPIDER_MODULES = ["crawler.spiders"]
NEWSPIDER_MODULE = "crawler.spiders"

# ---------------- 抓取礼貌与并发 ----------------
ROBOTSTXT_OBEY = False  # 靶场自建，无 robots；真实站点请改成 True 并遵守协议
COOKIES_ENABLED = False
TELNETCONSOLE_ENABLED = False
DOWNLOAD_DELAY = float(os.getenv("CRAWL_DOWNLOAD_DELAY", "0.05"))
CONCURRENT_REQUESTS = 4
CONCURRENT_REQUESTS_PER_DOMAIN = 4
DOWNLOAD_TIMEOUT = 10
LOG_LEVEL = os.getenv("CRAWL_LOG_LEVEL", "INFO")

# ---------------- 重试策略 ----------------
# 429 不交给 Scrapy 的 RetryMiddleware（它只会用同一个代理重试）；
# 统一由 ProxyPoolMiddleware 换一个出口 IP 重试。
RETRY_ENABLED = True
RETRY_TIMES = 2
RETRY_HTTP_CODES = [500, 502, 503, 504, 408]

# ---------------- 中间件 ----------------
DOWNLOADER_MIDDLEWARES = {
    "scrapy.downloadermiddlewares.retry.RetryMiddleware": 550,
    "crawler.middlewares.ProxyPoolMiddleware": 560,
    "crawler.middlewares.RandomUserAgentMiddleware": 565,
}

ITEM_PIPELINES = {
    "crawler.pipelines.CleanPipeline": 300,
    "crawler.pipelines.DedupePipeline": 400,
    "crawler.pipelines.StoragePipeline": 500,
}

# ---------------- 业务配置 ----------------
LAB_BASE_URL = os.getenv("LAB_BASE_URL", "http://127.0.0.1:8100")
PROXY_API_URL = os.getenv("PROXY_API_URL", LAB_BASE_URL.rstrip("/") + "/proxy/pool")
PROXY_POOL_ENABLED = os.getenv("PROXY_POOL_ENABLED", "1") not in ("0", "false", "False")
PROXY_MAX_FAILURES = int(os.getenv("PROXY_MAX_FAILURES", "3"))  # 单个代理故障（5xx/连接异常）3 次淘汰；429 只冷却不计失败
PROXY_MIN_ALIVE = int(os.getenv("PROXY_MIN_ALIVE", "3"))  # 可用不足 3 个自动刷新
PROXY_REFRESH_COOLDOWN = float(os.getenv("PROXY_REFRESH_COOLDOWN", "1.0"))
PROXY_MAX_ROTATE = int(os.getenv("PROXY_MAX_ROTATE", "6"))  # 单个请求最多换 6 次代理

DATA_FILE = os.getenv("CRAWL_DATA_FILE", str(ROOT / "data" / "items.jsonl"))
MONGO_URI = os.getenv("MONGO_URI", "")
MONGO_DB = os.getenv("MONGO_DB", "anti_crawl_lab")
REDIS_URL = os.getenv("REDIS_URL", "")

MEMUSAGE_ENABLED = False
REQUEST_FINGERPRINTER_IMPLEMENTATION = "2.7"
FEED_EXPORT_ENCODING = "utf-8"
