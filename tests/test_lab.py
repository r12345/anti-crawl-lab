"""靶场反爬行为集成测试：UA / Referer / 限速 / 密钥 / sign / 滑块 逐项验证。

靶场按出口 IP 限速，直连用例用 `X-Forwarded-For` 给每个用例分配独立出口桶，避免互相干扰；
只有 test_rate_limit 故意裸发请求去触发 429。
"""
import itertools
import time

import httpx

from crawler.captcha import solve_slider
from crawler.js_engine import call_asset

BROWSER_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
)
_ip_seq = itertools.count(1)


def fresh_ip() -> str:
    n = next(_ip_seq)
    return f"10.99.{n // 250}.{n % 250 + 1}"


def headers_for(lab, ip: str | None = None, ua: str = BROWSER_UA, referer: str | None = None) -> dict:
    base = lab["base_url"]
    h = {
        "User-Agent": ua,
        "Referer": base + "/gov/list?page=1" if referer is None else referer,
        "X-Forwarded-For": ip or fresh_ip(),
    }
    return h


def call(lab, method: str, path: str, *, ip: str | None = None, retry_429: bool = True, **kwargs) -> httpx.Response:
    base = lab["base_url"]
    ip = ip or fresh_ip()
    headers = headers_for(lab, ip)
    headers.update(kwargs.pop("headers", {}))
    for _ in range(4):
        resp = httpx.request(method, base + path, headers=headers, trust_env=False, timeout=10, **kwargs)
        if resp.status_code != 429 or not retry_429:
            return resp
        time.sleep(float(resp.headers.get("retry-after", "0.3")) + 0.05)
    return resp


def test_health(lab):
    r = call(lab, "GET", "/health")
    assert r.status_code == 200 and r.json()["status"] == "ok"


def test_scrapy_default_ua_is_blocked(lab):
    base = lab["base_url"]
    for ua in ("Scrapy/2.20.0 (+https://scrapy.org)", "python-requests/2.32.3", "curl/8.5.0"):
        r = httpx.get(
            base + "/gov/list?page=1",
            headers={"User-Agent": ua, "Referer": base + "/gov/", "X-Forwarded-For": fresh_ip()},
            trust_env=False,
            timeout=5,
        )
        assert r.status_code == 403, ua
        assert "user-agent" in r.json()["detail"]


def test_gov_list_requires_referer(lab):
    r = call(lab, "GET", "/gov/list?page=1", headers={"Referer": ""})
    assert r.status_code == 403


def test_gov_detail_requires_list_referer(lab):
    base = lab["base_url"]
    ip = fresh_ip()
    # 不带 Referer
    r = httpx.get(base + "/gov/detail/1", headers={"User-Agent": BROWSER_UA, "X-Forwarded-For": ip},
                  trust_env=False, timeout=5)
    assert r.status_code == 403
    # Referer 不是列表页
    r = httpx.get(base + "/gov/detail/1",
                  headers={"User-Agent": BROWSER_UA, "Referer": base + "/gov/other", "X-Forwarded-For": ip},
                  trust_env=False, timeout=5)
    assert r.status_code == 403
    r = call(lab, "GET", "/gov/detail/1", ip=ip)
    assert r.status_code == 200


def test_gov_detail_hides_digits_behind_spans(lab):
    r = call(lab, "GET", "/gov/detail/1")
    assert r.status_code == 200
    assert 'class="d" data-k="s' in r.text
    # 正文区不直接出现阿拉伯数字：去掉标签后的可见文本里没有任何数字（数字全在 span 的 data-k 里）
    import re as _re

    body_part = r.text.split('<div class="article-content">', 1)[1].split("<script")[0]
    visible = _re.sub(r"<[^>]+>", "", body_part)
    assert "data-k" in body_part
    assert visible.strip() and not any(ch.isdigit() for ch in visible)


def test_rate_limit_returns_429_with_retry_after(lab):
    base = lab["base_url"]
    ip = fresh_ip()
    headers = headers_for(lab, ip)
    with httpx.Client(headers=headers, trust_env=False, timeout=5) as client:
        codes = [client.get(base + "/gov/list?page=1").status_code for _ in range(14)]
        r = client.get(base + "/gov/list?page=1")  # 窗口内继续打，一定被限速
    assert 1 <= codes.count(200) <= 8
    assert codes.count(429) >= 1
    assert r.status_code == 429 and "retry-after" in r.headers


def test_novel_cipher_requires_valid_key(lab):
    # 不带 key 直接取密文 -> 422
    r = call(lab, "GET", "/api/getchpcontent?book_id=1&chapter_id=1")
    assert r.status_code == 422
    # 伪造 key -> 403
    r = call(lab, "GET", "/api/getchpcontent?book_id=1&chapter_id=1&key=deadbeefdeadbeef")
    assert r.status_code == 403

    # 正常换 key -> 取密文 -> 用站点 JS 解密
    r = call(lab, "POST", "/api/getchptkey", json={"book_id": 1, "chapter_id": 1})
    assert r.status_code == 200
    key = r.json()["key"]
    r = call(lab, "GET", f"/api/getchpcontent?book_id=1&chapter_id=1&key={key}")
    assert r.status_code == 200
    data = r.json()
    assert data["algo"] == "rc4" and data["cipher"] and "content" not in data

    plain = call_asset(lab["base_url"] + "/assets/crypto.js", "chpDecrypt", data["cipher"], key)
    assert len(plain) > 200 and "\ufffd" not in plain
    # key 不能串章节用
    r = call(lab, "GET", f"/api/getchpcontent?book_id=1&chapter_id=2&key={key}")
    assert r.status_code == 403


def test_cls_sign_and_ts_window(lab):
    base = lab["base_url"]
    ts = int(time.time() * 1000)
    sign = call_asset(base + "/assets/sign.js", "telegraphSign", 1, ts)
    assert len(sign) == 32

    # 正常签名 -> 200，一页 10 条
    r = call(lab, "GET", f"/cls/telegraph?page=1&ts={ts}&sign={sign}")
    assert r.status_code == 200
    body = r.json()
    assert body["page"] == 1 and body["total"] == 45 and len(body["items"]) == 10

    # 错签名 -> 403
    r = call(lab, "GET", f"/cls/telegraph?page=1&ts={ts}&sign={'0' * 32}")
    assert r.status_code == 403
    # 过期 ts（即使签名算对）-> 403
    old_ts = ts - 10 * 60 * 1000
    old_sign = call_asset(base + "/assets/sign.js", "telegraphSign", 1, old_ts)
    r = call(lab, "GET", f"/cls/telegraph?page=1&ts={old_ts}&sign={old_sign}")
    assert r.status_code == 403


def test_captcha_requires_human_trail_and_right_offset(lab):
    base = lab["base_url"]
    ip_solver = fresh_ip()  # 求解器用一个独立出口桶
    ip = fresh_ip()  # 后面故意发错的请求用另一个出口桶

    # 1) 求解器完整流程（带合规轨迹）可以通过并取到数据
    result = solve_slider(base, headers={"X-Forwarded-For": ip_solver})
    assert len(result["items"]) == 5
    assert result["score"] < 2.0

    h = {"User-Agent": BROWSER_UA, "X-Forwarded-For": ip}
    ch = httpx.get(base + "/captcha/slider", headers=h, trust_env=False, timeout=5).json()

    # 2) 只有坐标、没有轨迹 -> 403
    r = httpx.post(base + "/captcha/verify", json={"token": ch["token"], "x": 100}, headers=h, trust_env=False, timeout=5)
    assert r.status_code == 403 and "trail" in r.json()["detail"]

    # 3) 轨迹太短（机器人瞬移）-> 403
    trail = [{"x": i * 25, "t": i * 5} for i in range(5)]
    r = httpx.post(base + "/captcha/verify", json={"token": ch["token"], "x": trail[-1]["x"], "trail": trail},
                   headers=h, trust_env=False, timeout=5)
    assert r.status_code == 403 and "trail" in r.json()["detail"]

    # 4) 轨迹合规但坐标不对 -> 403 wrong offset
    trail = [{"x": i * 25, "t": i * 60} for i in range(5)]
    r = httpx.post(base + "/captcha/verify", json={"token": ch["token"], "x": trail[-1]["x"], "trail": trail},
                   headers=h, trust_env=False, timeout=5)
    assert r.status_code == 403 and "offset" in r.json()["detail"]

    # 5) 没有 captcha token 取数据 -> 403
    r = httpx.get(base + "/captcha/data", headers=h, trust_env=False, timeout=5)
    assert r.status_code == 403


def test_proxy_pool_api_lists_live_and_broken_proxies(lab):
    r = call(lab, "GET", "/proxy/pool")
    proxies = r.json()["proxies"]
    assert len(proxies) == 4
    base = lab["base_url"]
    for proxy in proxies[:-1]:
        headers = headers_for(lab)
        r = httpx.get(base + "/gov/list?page=1", headers=headers, proxy=proxy, trust_env=False, timeout=10)
        assert r.status_code == 200
    # 最后一个是故障代理，固定 502（不占用限速桶）
    headers = headers_for(lab)
    r = httpx.get(base + "/gov/list?page=1", headers=headers, proxy=proxies[-1], trust_env=False, timeout=10)
    assert r.status_code == 502
