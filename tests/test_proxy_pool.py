"""代理池单元测试：随机取用、失败 3 次淘汰、可用不足自动补充、异常兜底、并发安全。"""
import threading

from crawler.proxy_pool import ProxyPool


def make_pool(proxies, **kwargs):
    calls = {"n": 0}

    def fetch():
        calls["n"] += 1
        return list(proxies)

    defaults = dict(max_failures=3, min_alive=3, cooldown=0.0)
    defaults.update(kwargs)
    return ProxyPool(fetch, **defaults), calls


def test_get_from_fetched_list_and_fetch_once():
    pool, calls = make_pool(["p1", "p2", "p3"])
    got = {pool.get() for _ in range(60)}
    assert got == {"p1", "p2", "p3"}
    assert calls["n"] == 1
    stats = pool.stats()
    assert stats["alive"] == 3 and stats["total"] == 3 and stats["evicted"] == 0


def test_evict_after_max_failures():
    pool, _ = make_pool(["p1", "p2", "p3", "p4"], max_failures=3, min_alive=2)
    assert pool.get() is not None  # 首次调用触发拉取，把 4 个代理装进池子
    assert pool.report_failure("p4") is False
    assert pool.report_failure("p4") is False
    assert pool.report_failure("p4") is True  # 第 3 次失败 -> 淘汰
    assert pool.report_failure("p4") is False  # 已淘汰不重复计数
    assert "p4" not in pool.alive()
    assert pool.evicted_count == 1
    assert {pool.get() for _ in range(60)} <= {"p1", "p2", "p3"}


def test_success_offsets_failure():
    pool, _ = make_pool(["p1", "p2", "p3"], max_failures=3)
    assert pool.get() is not None
    pool.report_failure("p1")
    pool.report_failure("p1")
    pool.report_success("p1")  # 成功一次抵消一次失败：fails 2 -> 1
    assert pool.report_failure("p1") is False  # 第 2 次失败（未到 3）
    assert "p1" in pool.alive()
    assert pool.report_failure("p1") is True
    assert "p1" not in pool.alive()


def test_rate_limited_does_not_evict_and_cools_down():
    # 429 只说明出口被限速，代理本身是好的：无论触发多少次都不能淘汰
    pool, _ = make_pool(["p1", "p2", "p3", "p4"], max_failures=3, min_alive=2)
    assert pool.get() is not None
    for _ in range(10):
        pool.report_rate_limited("p1", retry_after=5.0)
    assert "p1" in pool.alive()
    assert pool.stats()["evicted"] == 0
    # 冷却期内优先把流量分给其他出口
    got = {pool.get() for _ in range(80)}
    assert "p1" not in got and got <= {"p2", "p3", "p4"}


def test_get_excludes_tried_proxies_and_falls_back():
    pool, _ = make_pool(["p1", "p2", "p3"])
    got = {pool.get(exclude={"p1", "p2"}) for _ in range(30)}
    assert got == {"p3"}
    # 全部被排除时不能返回 None，退回全量里挑一个继续重试
    assert pool.get(exclude={"p1", "p2", "p3"}) in {"p1", "p2", "p3"}


def test_refresh_when_alive_below_min():
    seq = [["p1"], ["p1", "p2", "p3"]]
    calls = {"n": 0}

    def fetch():
        calls["n"] += 1
        return list(seq[min(calls["n"] - 1, len(seq) - 1)])

    pool = ProxyPool(fetch, max_failures=3, min_alive=3, cooldown=0.0)
    assert pool.get() == "p1"  # 首次拉取只给 1 个，可用不足 3
    assert calls["n"] == 1
    got = {pool.get() for _ in range(60)}
    assert got == {"p1", "p2", "p3"}
    assert calls["n"] == 2  # 第二次 get 触发刷新后不再重复拉取
    assert pool.stats()["refresh_count"] == 2


def test_no_refresh_when_enough_alive():
    pool, calls = make_pool(["p1", "p2", "p3", "p4"], max_failures=3, min_alive=3)
    for _ in range(20):
        pool.get()
    assert calls["n"] == 1


def test_returns_none_when_empty():
    pool = ProxyPool(lambda: [], min_alive=3, cooldown=0.0)
    assert pool.get() is None


def test_fetcher_exception_is_swallowed():
    def boom():
        raise RuntimeError("api down")

    pool = ProxyPool(boom, min_alive=1, cooldown=0.0)
    assert pool.get() is None
    assert pool.stats()["refresh_count"] == 1


def test_concurrent_get_and_report():
    pool, _ = make_pool(["p1", "p2", "p3", "p4"], max_failures=3, min_alive=2)
    errors: list[Exception] = []

    def worker(seed: int):
        try:
            for i in range(200):
                proxy = pool.get()
                assert proxy is not None
                if (i + seed) % 5 == 0:
                    pool.report_failure(proxy)
                else:
                    pool.report_success(proxy)
        except Exception as exc:  # noqa: BLE001
            errors.append(exc)

    threads = [threading.Thread(target=worker, args=(s,)) for s in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert not errors
    assert pool.stats()["alive"] >= 2
