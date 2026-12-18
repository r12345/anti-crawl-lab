"""代理池：API 拉取、随机取用、失败计数淘汰、可用不足自动补充。

面试常问的三个点，这里有明确答案：
1. 淘汰规则：按代理维度累计失败次数，达到 max_failures 就标记淘汰，不再参与随机；
2. 补充时机：get() 时发现可用代理少于 min_alive，触发一次刷新（带 cooldown 防抖，避免把 API 打爆）；
3. 并发安全：取用/上报/刷新全部走锁；刷新用独立锁，避免多线程同时拉 API。

429 与 502 的区别（踩过的坑）：
- 429 说明代理本身是好的，只是这个出口被目标站限速了，不能计入失败次数，否则高速抓取时
  好代理会被成批误淘汰；429 只给代理打一个冷却时间（cool_until），冷却期内优先用别的出口；
- 只有 502/503/504/连接异常才算代理故障，累计达到 max_failures 才淘汰。
"""
from __future__ import annotations

import random
import threading
import time
from typing import Callable

import httpx


def fetch_proxies_from_api(url: str, timeout: float = 3.0) -> list[str]:
    resp = httpx.get(url, timeout=timeout, trust_env=False)
    resp.raise_for_status()
    data = resp.json()
    return [str(p) for p in data.get("proxies", [])]


class ProxyPool:
    def __init__(
        self,
        fetcher: Callable[[], list[str]],
        *,
        max_failures: int = 3,
        min_alive: int = 3,
        cooldown: float = 1.0,
    ) -> None:
        self._fetch = fetcher
        self.max_failures = max_failures
        self.min_alive = min_alive
        self.cooldown = cooldown
        self._state: dict[str, dict] = {}
        self._lock = threading.Lock()
        self._refresh_lock = threading.Lock()
        self._last_refresh = float("-inf")
        self.refresh_count = 0
        self.evicted_count = 0

    @classmethod
    def from_api(cls, url: str, **kwargs) -> "ProxyPool":
        return cls(lambda: fetch_proxies_from_api(url), **kwargs)

    # ---------- 内部 ----------
    def _alive_locked(self) -> list[str]:
        return [p for p, st in self._state.items() if not st["evicted"]]

    def _ensure(self) -> None:
        with self._lock:
            need = len(self._alive_locked()) < self.min_alive
        if not need:
            return
        with self._refresh_lock:
            with self._lock:
                if len(self._alive_locked()) >= self.min_alive:
                    return
                if time.monotonic() - self._last_refresh < self.cooldown:
                    return
                self._last_refresh = time.monotonic()
            try:
                fresh = self._fetch() or []
            except Exception:  # noqa: BLE001 —— 拉取失败不应让爬虫直接崩
                fresh = []
            with self._lock:
                self.refresh_count += 1
                for p in fresh:
                    st = self._state.get(p)
                    if st is None:
                        self._state[p] = {"fails": 0, "ok": 0, "evicted": False, "cool_until": 0.0}
                    elif st["evicted"]:
                        # 刷新回来的新批次里再次出现，视为重新下发的全新出口
                        st["fails"] = 0
                        st["evicted"] = False
                        st["cool_until"] = 0.0

    # ---------- 对外 ----------
    def get(self, exclude: set[str] | None = None) -> str | None:
        """取一个代理。

        exclude：本次重试已经试过的代理，尽量避开；优先选不在冷却期的代理，
        全部在冷却时返回最早解冻的那个（调用方应已按 Retry-After 退避）。
        """
        self._ensure()
        now = time.monotonic()
        with self._lock:
            alive = self._alive_locked()
            if not alive:
                return None
            candidates = [p for p in alive if p not in (exclude or set())]
            if not candidates:  # 都试过了，只能从头再来
                candidates = alive
            ready = [p for p in candidates if self._state[p].get("cool_until", 0.0) <= now]
            if ready:
                return random.choice(ready)
            return min(candidates, key=lambda p: self._state[p].get("cool_until", 0.0))

    def report_failure(self, proxy: str) -> bool:
        """记录一次代理故障（5xx/连接异常）；返回本次是否触发淘汰。"""
        with self._lock:
            st = self._state.get(proxy)
            if st is None:
                return False
            st["fails"] += 1
            if not st["evicted"] and st["fails"] >= self.max_failures:
                st["evicted"] = True
                self.evicted_count += 1
                return True
            return False

    def report_rate_limited(self, proxy: str, retry_after: float = 0.5) -> None:
        """记录一次限速（429）：只让这个出口冷却一会儿，不累计失败、不淘汰。"""
        with self._lock:
            st = self._state.get(proxy)
            if st is None or st["evicted"]:
                return
            until = time.monotonic() + max(0.0, retry_after)
            st["cool_until"] = max(st.get("cool_until", 0.0), until)

    def report_success(self, proxy: str) -> None:
        with self._lock:
            st = self._state.get(proxy)
            if st is None or st["evicted"]:
                return
            st["ok"] += 1
            if st["fails"] > 0:
                st["fails"] -= 1  # 成功一次抵消一次失败，避免偶发抖动被误杀

    def alive(self) -> list[str]:
        with self._lock:
            return self._alive_locked()

    def stats(self) -> dict:
        with self._lock:
            return {
                "total": len(self._state),
                "alive": len(self._alive_locked()),
                "evicted": self.evicted_count,
                "refresh_count": self.refresh_count,
                "proxies": {p: dict(st) for p, st in self._state.items()},
            }
