"""滑块验证码求解：缺口检测（亮度归一化模板匹配）+ 模拟人手拖动轨迹 + 换 token 取数。

靶场的滑块洞口是把原图压暗（×0.32）得到的，所以不能直接拿拼图块做像素差：
对每个候选横坐标 x，先拟合一个最优亮度系数 k（最小二乘），再用 |洞口 - k * 拼图| 的残差打分，
残差最小的 x 就是缺口位置。这样即使目标站随机调整洞口亮度也不受影响。
"""
from __future__ import annotations

import base64
import io
import random
import time

import httpx
import numpy as np
from PIL import Image

from crawler.js_engine import DEFAULT_HEADERS


class CaptchaError(RuntimeError):
    pass


def find_gap(bg_bytes: bytes, puzzle_bytes: bytes) -> tuple[int, float]:
    """返回 (缺口横坐标, 最小残差)。"""
    bg = np.asarray(Image.open(io.BytesIO(bg_bytes)).convert("RGB"), dtype=np.float32)
    pz = np.asarray(Image.open(io.BytesIO(puzzle_bytes)).convert("RGBA"), dtype=np.float32)
    rgb, mask = pz[..., :3], pz[..., 3] > 128
    ys, xs = np.where(mask)
    if len(xs) == 0:
        raise CaptchaError("puzzle has no opaque pixels")

    ph, pw = pz.shape[:2]
    h, w = bg.shape[:2]
    if ph > h or pw > w:
        raise CaptchaError("puzzle larger than background")

    pvals = rgb[ys, xs]
    denom = float((pvals * pvals).sum()) or 1.0

    best_x, best_score = 0, float("inf")
    for x in range(0, w - pw + 1):
        region = bg[ys, xs + x]
        k = float((region * pvals).sum()) / denom  # 拟合洞口亮度系数
        score = float(np.abs(region - k * pvals).mean())
        if score < best_score:
            best_x, best_score = x, score
    return best_x, best_score


def build_trail(offset: int, rng: random.Random | None = None) -> list[dict]:
    """生成一条「先快后慢、不回退、到点停顿再松手」的拖动轨迹，并带时间戳。"""
    rng = rng or random.Random()
    n = rng.randint(14, 22)
    points: list[dict] = []
    t = 0
    last_x = 0
    for i in range(1, n):
        frac = i / n
        eased = 1 - (1 - frac) ** 3  # ease-out：起步快、临近终点慢
        x = int(round(offset * eased + rng.uniform(-1.5, 1.5)))
        x = max(last_x, min(offset, x))
        t += rng.randint(12, 36)
        points.append({"x": x, "t": t})
        last_x = x
    t += rng.randint(40, 80)
    points.append({"x": offset, "t": t})
    return points


def _request(client: httpx.Client, method: str, url: str, *, retries: int = 3, **kwargs) -> httpx.Response:
    """被限速（429）时按 Retry-After 等待后重试——真实站点和靶场都会限速，等一等比硬撞稳。"""
    resp = client.request(method, url, **kwargs)
    for _ in range(retries):
        if resp.status_code != 429:
            break
        time.sleep(float(resp.headers.get("retry-after", "0.3")) + 0.05)
        resp = client.request(method, url, **kwargs)
    return resp


def solve_slider(
    base_url: str,
    *,
    timeout: float = 15.0,
    rng: random.Random | None = None,
    headers: dict[str, str] | None = None,
) -> dict:
    """完整走一遍：拿挑战 -> 找缺口 -> 拖动 -> 换 token -> 取受保护数据。"""
    base = base_url.rstrip("/")
    req_headers = {
        "User-Agent": DEFAULT_HEADERS["User-Agent"],
        "Referer": base + "/captcha/",
    }
    if headers:
        req_headers.update(headers)
    with httpx.Client(timeout=timeout, headers=req_headers, trust_env=False) as client:
        ch = _request(client, "GET", base + "/captcha/slider")
        if ch.status_code != 200:
            raise CaptchaError(f"get challenge failed: {ch.status_code} {ch.text[:120]}")
        data = ch.json()

        offset, score = find_gap(base64.b64decode(data["bg"]), base64.b64decode(data["puzzle"]))
        trail = build_trail(offset, rng)
        resp = _request(
            client,
            "POST",
            base + "/captcha/verify",
            json={"token": data["token"], "x": trail[-1]["x"], "trail": trail},
        )
        body = resp.json() if resp.headers.get("content-type", "").startswith("application/json") else {}
        if resp.status_code != 200 or not body.get("pass"):
            raise CaptchaError(f"verify failed: {resp.status_code} {body or resp.text[:160]}")

        r = _request(client, "GET", base + "/captcha/data", headers={"X-Captcha-Token": body["captcha_token"]})
        if r.status_code != 200:
            raise CaptchaError(f"fetch data failed: {r.status_code} {r.text[:160]}")
        return {"offset": offset, "score": round(score, 3), "elapsed_ms": body.get("elapsed_ms", 0), "items": r.json()["items"]}


if __name__ == "__main__":  # 手动验证：python -m crawler.captcha http://127.0.0.1:8100
    import json
    import sys

    base = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8100"
    result = solve_slider(base)
    print(json.dumps({k: v for k, v in result.items() if k != "items"}, ensure_ascii=False))
    for it in result["items"]:
        print(" ", it)
