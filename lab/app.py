"""anti-crawl-lab 靶场服务。

它不是真实站点，而是把简历 / 面试里常见的几类反爬手段做成「可复现、可验证」的本地服务：

  /gov/*            政务门户：UA 校验 + Referer 校验 + 占位 span 数字混淆 + 按出口 IP 限速
  /novel/* + /api/* 小说站：章节正文 RC4 加密，先换 key 再取密文，key 有 TTL
  /cls/*            快讯站：webpack bundle 里的 sign + ts 时间戳校验
  /captcha/*        滑块验证：缺口被压暗的模板匹配 + 拖动轨迹校验 + 通过后发 token 才能取数
  /proxy/pool       代理池 API：返回 3 个可用代理 + 1 个故障代理，供爬虫演示失败淘汰

所有数据均在 lab/dataset.py 里确定性生成，不涉及任何真实网站。
"""
from __future__ import annotations

import base64
import hashlib
import html
import io
import json
import os
import random
import secrets
import threading
import time
import uuid
from collections import defaultdict, deque
from datetime import datetime, timezone

import numpy as np
from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, JSONResponse
from PIL import Image, ImageDraw
from pydantic import BaseModel

from lab import dataset
from lab.assets_loader import asset_path, expected_sign, load_span_map, rc4_crypt

# ---------------------------- 配置 ----------------------------
RATE_LIMIT = int(os.getenv("LAB_RATE_LIMIT", "8"))  # 每个出口 IP 每窗口最大请求数
RATE_WINDOW = float(os.getenv("LAB_RATE_WINDOW", "1.0"))
KEY_TTL = 60.0
TS_TOLERANCE_MS = 60_000
CHALLENGE_TTL = 45.0
CAPTCHA_TOKEN_TTL = 300.0
BROWSER_UA_PREFIXES = (
    "scrapy", "python-requests", "python-urllib", "python-httpx",
    "curl", "wget", "go-http-client",
)

DEFAULT_PROXIES = [
    "http://127.0.0.1:8101",
    "http://127.0.0.1:8102",
    "http://127.0.0.1:8103",
    "http://127.0.0.1:8199",  # 故意放一个坏代理
]

CAPTCHA_RECORDS = [
    {"id": k, "title": t, "region": r, "amount": a}
    for k, (t, r, a) in enumerate(
        [
            ("城市更新项目招标公告", "东城区", 1280.5),
            ("智慧路灯改造二期", "高新区", 460.0),
            ("农村供水管网提升", "青龙县", 735.8),
            ("老旧小区加装电梯", "平城区", 320.0),
            ("污水处理厂扩建", "滨海新区", 2190.0),
        ],
        start=1,
    )
]


# ---------------------------- 状态 ----------------------------
class LabState:
    def __init__(self) -> None:
        self.news = dataset.build_news()
        self.news_by_id = {n["id"]: n for n in self.news}
        self.books = dataset.build_books()
        self.chapters = dataset.build_chapters()
        self.telegraphs = dataset.build_telegraphs()
        self.page_size_news = 10
        self.page_size_telegraph = 10

        self._rate: dict[str, deque] = defaultdict(deque)
        self.lock = threading.Lock()

        self.issued_keys: dict[str, tuple[int, int, float]] = {}
        self.challenges: dict[str, dict] = {}
        self.captcha_tokens: dict[str, float] = {}
        try:
            self.proxies = json.loads(os.getenv("LAB_PROXY_URLS", json.dumps(DEFAULT_PROXIES)))
        except Exception:
            self.proxies = list(DEFAULT_PROXIES)


STATE = LabState()
app = FastAPI(title="anti-crawl-lab", docs_url=None, redoc_url=None, openapi_url=None)


# ---------------------------- 工具 ----------------------------
def _client_key(request: Request) -> str:
    xff = request.headers.get("x-forwarded-for")
    if xff:
        return xff.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


def _rate_limit(request: Request) -> None:
    key = _client_key(request)
    now = time.monotonic()
    with STATE.lock:
        q = STATE._rate[key]
        while q and now - q[0] > RATE_WINDOW:
            q.popleft()
        if len(q) >= RATE_LIMIT:
            retry_after = max(0.05, RATE_WINDOW - (now - q[0]))
            raise HTTPException(
                status_code=429,
                detail=f"too many requests for {key}",
                headers={"Retry-After": f"{retry_after:.2f}"},
            )
        q.append(now)


def _guard(request: Request) -> None:
    """限速 + UA 校验。"""
    _rate_limit(request)
    ua = (request.headers.get("user-agent") or "").strip()
    if len(ua) < 16 or ua.lower().startswith(BROWSER_UA_PREFIXES):
        raise HTTPException(status_code=403, detail="blocked user-agent")


def _encode_digits(text: str, mapping: dict[str, str]) -> str:
    """把数字字符替换成 <span class="d" data-k="xx"></span> 占位节点。"""
    inv = {v: k for k, v in mapping.items()}
    out = []
    for ch in text:
        if ch in inv:
            out.append(f'<span class="d" data-k="{inv[ch]}"></span>')
        elif ch == "\n":
            out.append("\n")
        else:
            out.append(html.escape(ch))
    return "".join(out)


def _png_b64(img: Image.Image) -> str:
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return base64.b64encode(buf.getvalue()).decode("ascii")


# ---------------------------- 基础设施 ----------------------------
@app.get("/health")
def health() -> dict:
    return {"status": "ok", "time": datetime.now(timezone.utc).isoformat()}


@app.get("/proxy/pool")
def proxy_pool() -> dict:
    return {"proxies": STATE.proxies}


ASSET_FILES = {"span_map.js", "crypto.js", "sign.js"}


@app.get("/assets/{name}")
def asset(name: str) -> HTMLResponse:
    if name not in ASSET_FILES:
        raise HTTPException(status_code=404, detail="asset not found")
    return HTMLResponse(asset_path(name).read_text(encoding="utf-8"), media_type="application/javascript")


# ---------------------------- 站点一：政务门户 ----------------------------
GOV_PAGE_TMPL = """<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8"><title>政务公开 · 要闻动态</title></head>
<body>
<header><h1>高新区管委会 · 要闻动态</h1></header>
<ul class="news-list">
{items}
</ul>
<div class="pager">第 {page} / {pages} 页</div>
</body></html>
"""

GOV_DETAIL_TMPL = """<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8"><title>{title}</title></head>
<body>
<article>
  <h1 class="article-title">{title}</h1>
  <div class="article-meta">{meta}</div>
  <div class="article-content">
{paragraphs}
  </div>
</article>
<script src="/assets/span_map.js"></script>
</body></html>
"""


@app.get("/gov/list", response_class=HTMLResponse)
def gov_list(request: Request, page: int = Query(1, ge=1)) -> HTMLResponse:
    _guard(request)
    referer = request.headers.get("referer", "")
    if "gov" not in referer:
        raise HTTPException(status_code=403, detail="missing referer")
    pages = (len(STATE.news) + STATE.page_size_news - 1) // STATE.page_size_news
    if page > pages:
        raise HTTPException(status_code=404, detail="page not found")
    start = (page - 1) * STATE.page_size_news
    rows = []
    for n in STATE.news[start : start + STATE.page_size_news]:
        rows.append(
            f'<li><a href="/gov/detail/{n["id"]}">{html.escape(n["title"])}</a>'
            f'<span class="date">{n["publish_time"][:10]}</span></li>'
        )
    return HTMLResponse(GOV_PAGE_TMPL.format(items="\n".join(rows), page=page, pages=pages))


@app.get("/gov/detail/{news_id}", response_class=HTMLResponse)
def gov_detail(news_id: int, request: Request) -> HTMLResponse:
    _guard(request)
    referer = request.headers.get("referer", "")
    if "/gov/list" not in referer:
        raise HTTPException(status_code=403, detail="missing or illegal referer")
    item = STATE.news_by_id.get(news_id)
    if not item:
        raise HTTPException(status_code=404, detail="not found")

    smap = load_span_map()
    meta = (
        f'<span class="source">来源：{html.escape(item["source"])}</span>'
        f'<span class="publish">发布时间：{_encode_digits(item["publish_time"], smap)}</span>'
        f'<span class="views">浏览量：{_encode_digits(str(item["views"]), smap)}</span>'
    )
    paragraphs = "\n".join(
        f"    <p>{_encode_digits(p, smap)}</p>" for p in item["content"].split("\n\n")
    )
    return HTMLResponse(
        GOV_DETAIL_TMPL.format(title=html.escape(item["title"]), meta=meta, paragraphs=paragraphs)
    )


# ---------------------------- 站点二：小说站（密钥 + RC4 密文） ----------------------------
class ChapterKeyBody(BaseModel):
    book_id: int
    chapter_id: int


def _derive_key(book_id: int, chapter_id: int) -> str:
    bucket = int(time.time() // 30)
    raw = f"{book_id}:{chapter_id}:bucket-{bucket}:chp-salt"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


@app.get("/novel/books")
def novel_books(request: Request) -> dict:
    _guard(request)
    return {
        "books": [
            {
                "id": b["id"],
                "title": b["title"],
                "author": b["author"],
                "intro": b["intro"],
                "chapters": b["chapters"],
            }
            for b in STATE.books
        ]
    }


@app.post("/api/getchptkey")
def get_chpt_key(body: ChapterKeyBody, request: Request) -> dict:
    _guard(request)
    ch = STATE.chapters.get((body.book_id, body.chapter_id))
    if not ch:
        raise HTTPException(status_code=404, detail="chapter not found")
    key = _derive_key(body.book_id, body.chapter_id)
    now = time.time()
    with STATE.lock:
        for k in [k for k, v in STATE.issued_keys.items() if v[2] < now]:
            STATE.issued_keys.pop(k, None)
        STATE.issued_keys[key] = (body.book_id, body.chapter_id, now + KEY_TTL)
    return {"key": key, "expires_in": KEY_TTL, "algo": "rc4", "chapter_title": ch["title"]}


@app.get("/api/getchpcontent")
def get_chp_content(
    request: Request,
    book_id: int = Query(...),
    chapter_id: int = Query(...),
    key: str = Query(...),
) -> dict:
    _guard(request)
    ch = STATE.chapters.get((book_id, chapter_id))
    if not ch:
        raise HTTPException(status_code=404, detail="chapter not found")
    with STATE.lock:
        rec = STATE.issued_keys.get(key)
        if not rec or rec[0] != book_id or rec[1] != chapter_id or rec[2] < time.time():
            raise HTTPException(status_code=403, detail="invalid or expired key")
    return {
        "book_id": book_id,
        "chapter_id": chapter_id,
        "book_title": ch["book_title"],
        "title": ch["title"],
        "algo": "rc4",
        "words": ch["words"],
        "cipher": rc4_crypt(key, ch["content"]),
    }


# ---------------------------- 站点三：快讯（webpack sign） ----------------------------
@app.get("/cls/telegraph")
def cls_telegraph(
    request: Request,
    page: int = Query(1, ge=1),
    ts: int = Query(...),
    sign: str = Query(...),
) -> dict:
    _guard(request)
    now_ms = int(time.time() * 1000)
    if abs(now_ms - ts) > TS_TOLERANCE_MS:
        raise HTTPException(status_code=403, detail="ts expired")
    if sign.lower() != expected_sign(page, ts):
        raise HTTPException(status_code=403, detail="bad sign")
    size = STATE.page_size_telegraph
    total = len(STATE.telegraphs)
    pages = (total + size - 1) // size
    if page > pages:
        raise HTTPException(status_code=404, detail="page not found")
    start = (page - 1) * size
    return {"page": page, "pages": pages, "total": total, "items": STATE.telegraphs[start : start + size]}


# ---------------------------- 滑块验证码 ----------------------------
def _make_bg(rng: random.Random, w: int, h: int) -> np.ndarray:
    c1 = np.array([rng.randint(40, 190) for _ in range(3)], dtype=np.float32)
    c2 = np.array([rng.randint(50, 220) for _ in range(3)], dtype=np.float32)
    xs = np.linspace(0, 1, w, dtype=np.float32)[None, :, None]
    ys = np.linspace(0, 1, h, dtype=np.float32)[:, None, None]
    t = xs * rng.uniform(0.3, 0.9) + ys * rng.uniform(0.2, 0.6)
    img = c1[None, None, :] * (1 - t) + c2[None, None, :] * t
    noise = np.random.default_rng(rng.randint(0, 10**6)).normal(0, 8, size=img.shape)
    img = np.clip(img + noise, 0, 255).astype(np.uint8)
    base = Image.fromarray(img)
    draw = ImageDraw.Draw(base)
    for _ in range(20):
        x0, y0 = rng.randint(0, w - 10), rng.randint(0, h - 10)
        x1 = min(w - 1, x0 + rng.randint(14, 100))
        y1 = min(h - 1, y0 + rng.randint(10, 70))
        color = tuple(rng.randint(20, 245) for _ in range(3))
        if rng.random() < 0.5:
            draw.ellipse([x0, y0, x1, y1], outline=color, width=rng.randint(1, 3))
        else:
            draw.rectangle([x0, y0, x1, y1], outline=color, width=rng.randint(1, 3))
    return np.asarray(base, dtype=np.float32)


def _make_slider() -> dict:
    w, h, s = 260, 160, 44
    rng = random.Random(secrets.randbits(32))
    arr = _make_bg(rng, w, h)
    gap_x = rng.randint(72, w - s - 12)
    gap_y = rng.randint(18, h - s - 14)

    mask = np.ones((s, s), dtype=bool)
    c = 9
    mask[:c, :c] = False
    mask[:c, -c:] = False
    mask[-c:, :c] = False
    mask[-c:, -c:] = False

    tile = arr[gap_y : gap_y + s, gap_x : gap_x + s].copy()
    region = arr[gap_y : gap_y + s, gap_x : gap_x + s]
    region[mask] = region[mask] * 0.32  # 洞口压暗，和真实滑块一致

    # 拼图块与背景同高，块画在 (gap_y, 0)，前端拖动时只需沿 x 轴平移
    tile_u8 = np.zeros((s, s, 3), dtype=np.uint8)
    tile_u8[mask] = tile[mask].astype(np.uint8)
    puzzle = np.zeros((h, s, 4), dtype=np.uint8)
    puzzle[gap_y : gap_y + s, :, :3] = tile_u8
    alpha = np.zeros((h, s), dtype=np.uint8)
    alpha[gap_y : gap_y + s][mask] = 255
    puzzle[..., 3] = alpha

    return {
        "width": w,
        "height": h,
        "tile": s,
        "gap_x": gap_x,
        "gap_y": gap_y,
        "bg": _png_b64(Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8))),
        "puzzle": _png_b64(Image.fromarray(puzzle, mode="RGBA")),
    }


class TrailPoint(BaseModel):
    x: int
    t: int


class CaptchaVerifyBody(BaseModel):
    token: str
    x: int
    trail: list[TrailPoint] | None = None


@app.get("/captcha/slider")
def captcha_slider(request: Request) -> dict:
    _guard(request)
    data = _make_slider()
    true_x = data.pop("gap_x")
    token = uuid.uuid4().hex
    now = time.time()
    with STATE.lock:
        for k in [k for k, v in STATE.challenges.items() if v["exp"] < now]:
            STATE.challenges.pop(k, None)
        STATE.challenges[token] = {"x": true_x, "exp": now + CHALLENGE_TTL, "tried": 0}
    data["token"] = token
    data["expires_in"] = CHALLENGE_TTL
    return data


@app.post("/captcha/verify")
def captcha_verify(body: CaptchaVerifyBody, request: Request) -> JSONResponse:
    _guard(request)
    now = time.time()
    with STATE.lock:
        ch = STATE.challenges.get(body.token)
        if not ch or ch["exp"] < now:
            return JSONResponse(status_code=403, content={"pass": False, "detail": "challenge expired"})
        if ch["tried"] >= 3:
            STATE.challenges.pop(body.token, None)
            return JSONResponse(status_code=403, content={"pass": False, "detail": "too many attempts"})

        trail = body.trail
        if not trail or len(trail) < 5:
            ch["tried"] += 1
            return JSONResponse(status_code=403, content={"pass": False, "detail": "missing or too short drag trail"})
        xs = [p.x for p in trail]
        ts = [p.t for p in trail]
        duration = ts[-1] - ts[0]
        if (
            xs[-1] != body.x
            or any(b < a for a, b in zip(xs, xs[1:]))
            or any(b < a for a, b in zip(ts, ts[1:]))
            or duration < 150
            or duration > 5000
        ):
            ch["tried"] += 1
            return JSONResponse(status_code=403, content={"pass": False, "detail": "suspicious drag trail"})

        if abs(body.x - ch["x"]) > 4:
            ch["tried"] += 1
            return JSONResponse(
                status_code=403, content={"pass": False, "detail": f"wrong offset (x={body.x})"}
            )

        STATE.challenges.pop(body.token, None)
        captcha_token = uuid.uuid4().hex
        STATE.captcha_tokens[captcha_token] = now + CAPTCHA_TOKEN_TTL
    return JSONResponse(
        {"pass": True, "captcha_token": captcha_token, "elapsed_ms": duration}
    )


@app.get("/captcha/data")
def captcha_data(request: Request) -> JSONResponse:
    _guard(request)
    token = request.headers.get("x-captcha-token", "")
    now = time.time()
    with STATE.lock:
        exp = STATE.captcha_tokens.get(token)
        valid = bool(exp and exp > now)
    if not valid:
        return JSONResponse(status_code=403, content={"detail": "valid captcha token required"})
    return JSONResponse({"items": CAPTCHA_RECORDS})
