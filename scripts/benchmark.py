"""对照实验：同样请求速率下，「单出口直连」vs「3 个代理轮换」的成功率。

靶场按出口 IP 限速 8 req/s。脚本以固定速率并发请求 /gov/list（带合规 UA 与 Referer），
分别统计两种方式的 200 / 429 数量、成功率和延迟。

用法：python -m scripts.benchmark [--base-url http://127.0.0.1:8100] [--requests 120]
"""
from __future__ import annotations

import argparse
import json
import random
import statistics
import threading
import time

import httpx

UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
)


def run_round(base_url: str, proxies: list[str | None], total: int, workers: int = 3, pace: float = 0.22) -> dict:
    """total 次请求均匀分给 workers 个线程，每个线程串行、每次请求后 sleep pace 秒。"""
    base = base_url.rstrip("/")
    per_worker = [total // workers + (1 if i < total % workers else 0) for i in range(workers)]
    lock = threading.Lock()
    statuses: dict[int, int] = {}
    latencies: list[float] = []

    def worker(idx: int, count: int) -> None:
        clients: dict[str | None, httpx.Client] = {}
        try:
            for i in range(count):
                proxy = proxies[(idx * count + i) % len(proxies)] if proxies else None
                client = clients.get(proxy)
                if client is None:
                    client = httpx.Client(
                        timeout=10,
                        trust_env=False,
                        proxy=proxy,
                        headers={"User-Agent": UA, "Referer": base + "/gov/"},
                    )
                    clients[proxy] = client
                t0 = time.perf_counter()
                try:
                    status = client.get(f"{base}/gov/list?page=1").status_code
                except Exception:  # noqa: BLE001
                    status = -1
                dt = (time.perf_counter() - t0) * 1000
                with lock:
                    statuses[status] = statuses.get(status, 0) + 1
                    latencies.append(dt)
                time.sleep(pace)
        finally:
            for client in clients.values():
                client.close()

    t0 = time.perf_counter()
    threads = [threading.Thread(target=worker, args=(i, per_worker[i])) for i in range(workers)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    elapsed = time.perf_counter() - t0

    ok = statuses.get(200, 0)
    lat_sorted = sorted(latencies)

    def pct(p: float) -> float:
        if not lat_sorted:
            return 0.0
        idx = min(len(lat_sorted) - 1, int(len(lat_sorted) * p))
        return round(lat_sorted[idx], 1)

    return {
        "total": total,
        "ok_200": ok,
        "status_counts": {str(k): v for k, v in sorted(statuses.items())},
        "success_rate": round(ok / total * 100, 1) if total else 0.0,
        "attempt_rps": round(total / elapsed, 1) if elapsed else 0.0,
        "elapsed_s": round(elapsed, 2),
        "latency_ms_p50": pct(0.5),
        "latency_ms_p95": pct(0.95),
        "mean_latency_ms": round(statistics.mean(latencies), 1) if latencies else 0.0,
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="直连 vs 代理池 对照实验")
    parser.add_argument("--base-url", default="http://127.0.0.1:8100")
    parser.add_argument("--requests", type=int, default=120)
    parser.add_argument("--workers", type=int, default=3)
    parser.add_argument("--pace", type=float, default=0.22)
    parser.add_argument("--out", default="data/benchmark.json")
    args = parser.parse_args(argv)

    base = args.base_url.rstrip("/")
    pool = httpx.get(base + "/proxy/pool", timeout=5, trust_env=False).json()["proxies"]
    good_proxies = pool[:-1] if len(pool) > 1 else pool  # 最后一个固定是故障代理，只取可用的

    # 两轮之间留出 1.2s，让限速窗口清空
    direct = run_round(base, [None], args.requests, args.workers, args.pace)
    time.sleep(1.2)
    pooled = run_round(base, good_proxies, args.requests, args.workers, args.pace)

    result = {"direct": direct, "proxy_pool": pooled, "good_proxies": good_proxies}
    with open(args.out, "w", encoding="utf-8") as fh:
        json.dump(result, fh, ensure_ascii=False, indent=2)

    print("模式\t\t成功/总数\t成功率\t429\t尝试速率(req/s)\tp50(ms)\tp95(ms)")
    for name, r in (("直连单出口", direct), ("3代理轮换", pooled)):
        print(
            f"{name}\t{r['ok_200']}/{r['total']}\t\t{r['success_rate']}%\t"
            f"{r['status_counts'].get('429', 0)}\t{r['attempt_rps']}\t\t\t{r['latency_ms_p50']}\t{r['latency_ms_p95']}"
        )
    print(f"结果已写入 {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
