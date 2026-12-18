"""下载器中间件：随机 UA + 代理池调度。"""
from __future__ import annotations

import logging

from crawler.proxy_pool import ProxyPool

# 常见浏览器 UA，避免 Scrapy 默认 UA 被靶场直接 403
UA_POOL = [
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36 Edg/124.0.0.0",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.4 Safari/605.1.15",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:127.0) Gecko/20100101 Firefox/127.0",
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36",
]


class RandomUserAgentMiddleware:
    """每个请求随机挑一个浏览器 UA，覆盖 Scrapy 默认的 "Scrapy/x.y"。"""

    def __init__(self, agents: list[str]) -> None:
        self.agents = agents or UA_POOL

    @classmethod
    def from_crawler(cls, crawler):
        return cls(list(crawler.settings.getlist("USER_AGENT_POOL")) or UA_POOL)

    def process_request(self, request):
        if not request.meta.get("dont_override_ua"):
            import random

            request.headers["User-Agent"] = random.choice(self.agents)
        return None


class ProxyPoolMiddleware:
    """把请求分发到代理池里的代理上；429/502/503/504 或连接异常时换一个代理重试。

    重试上限由 PROXY_MAX_ROTATE 控制（请求 meta["proxy_rotations"]），防止坏代理把请求打成死循环。
    """

    def __init__(self, pool: ProxyPool | None, max_rotate: int = 6, crawler=None) -> None:
        self.pool = pool
        self.max_rotate = max_rotate
        self.crawler = crawler
        self.logger = logging.getLogger(__name__)
        self._rotate_reasons: dict[str, int] = {}

    @classmethod
    def from_crawler(cls, crawler):
        api = crawler.settings.get("PROXY_API_URL")
        pool = None
        if api and crawler.settings.getbool("PROXY_POOL_ENABLED", True):
            pool = ProxyPool.from_api(
                api,
                max_failures=crawler.settings.getint("PROXY_MAX_FAILURES", 3),
                min_alive=crawler.settings.getint("PROXY_MIN_ALIVE", 3),
                cooldown=crawler.settings.getfloat("PROXY_REFRESH_COOLDOWN", 1.0),
            )
        return cls(pool=pool, max_rotate=crawler.settings.getint("PROXY_MAX_ROTATE", 6), crawler=crawler)

    # ---------- 统计 ----------
    def _inc(self, key: str, count: int = 1) -> None:
        if self.crawler is not None:
            self.crawler.stats.inc_value(key, count)

    def _inc_reason(self, reason: str) -> None:
        if self.crawler is not None:
            self.crawler.stats.inc_value(f"proxy_pool/rotate_reason/{reason}")

    # ---------- 钩子 ----------
    def process_request(self, request):
        if self.pool is None or request.meta.get("dont_proxy"):
            return None
        request.meta.setdefault("proxy_rotations", 0)
        proxy = self.pool.get()
        if proxy:
            request.meta["proxy"] = proxy
        else:
            self.logger.warning("proxy pool returned None for %s %s (meta=%s)", request.method, request.url, {k: v for k, v in request.meta.items() if k in ("proxy", "proxy_rotations", "dont_proxy")})
        return None

    def _rotate(self, request, reason: str):
        proxy = request.meta.get("proxy")
        if proxy and self.pool is not None:
            newly_evicted = self.pool.report_failure(proxy)
            self._inc("proxy_pool/failures")
            if newly_evicted:
                self._inc("proxy_pool/evictions")
                self.logger.warning("proxy evicted after %d failures: %s", self.pool.max_failures, proxy)

        rotations = int(request.meta.get("proxy_rotations", 0) or 0)
        if self.pool is None or rotations >= self.max_rotate:
            self._inc("proxy_pool/give_up")
            self.logger.warning("give up rotating proxy for %s (%s)", request.url, reason)
            return None

        new_meta = dict(request.meta)
        new_meta.pop("proxy", None)
        new_meta["proxy_rotations"] = rotations + 1
        new_meta["proxy_rotate_reason"] = reason
        retry = request.replace(
            meta=new_meta,
            dont_filter=True,
            priority=request.priority - 1,
        )
        self._inc("proxy_pool/rotations")
        self._inc_reason(reason)
        return retry

    def process_response(self, request, response):
        if self.pool is None or "proxy" not in request.meta:
            return response
        if response.status in (429, 502, 503, 504):
            retry = self._rotate(request, f"http_{response.status}")
            if retry is not None:
                return retry
            return response
        if response.status < 400:
            self.pool.report_success(request.meta["proxy"])
        return response

    def process_exception(self, request, exception):
        if self.pool is None or "proxy" not in request.meta:
            return None
        return self._rotate(request, type(exception).__name__)
