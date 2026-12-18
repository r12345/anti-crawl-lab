"""靶场（lab）与公共工具共享的资产处理逻辑。

站点 JS 是「唯一真源」：靶场渲染占位 span、校验 sign 时都用这里的函数读 JS 里的映射/规则。
"""
from __future__ import annotations

import base64
from functools import lru_cache
from pathlib import Path

ASSET_DIR = Path(__file__).resolve().parent / "assets"

SIGN_KEY = "cls_lab_demo_key"
SIGN_SALT_RAW = "app=CailianpressWeb&os=web&page={page}&sv=8.4.6&ts={ts}&key=" + SIGN_KEY


def asset_path(name: str) -> Path:
    return ASSET_DIR / name


@lru_cache(maxsize=1)
def load_span_map() -> dict:
    """执行站点 span_map.js 拿到占位符映射（与浏览器看到的一致）。"""
    from crawler.js_engine import call_source

    return call_source(asset_path("span_map.js").read_text(encoding="utf-8"), "getSpanMap")


def rc4_crypt(key: str, text: str) -> str:
    """RC4 对称加解密，返回 base64 字符串；与站点 crypto.js 的 chpDecrypt 互为逆运算。"""
    key_bytes = key.encode("utf-8")
    data = text.encode("utf-8")
    s = list(range(256))
    j = 0
    for i in range(256):
        j = (j + s[i] + key_bytes[i % len(key_bytes)]) & 255
        s[i], s[j] = s[j], s[i]
    out = bytearray(len(data))
    i = j = 0
    for k, byte in enumerate(data):
        i = (i + 1) & 255
        j = (j + s[i]) & 255
        s[i], s[j] = s[j], s[i]
        out[k] = byte ^ s[(s[i] + s[j]) & 255]
    return base64.b64encode(bytes(out)).decode("ascii")


def expected_sign(page: int, ts: int) -> str:
    """与站点 sign.js（模块 1）保持同一规则；tests/test_js_engine.py 会校验两者一致。"""
    import hashlib

    raw = SIGN_SALT_RAW.format(page=page, ts=ts)
    return hashlib.md5(raw.encode("utf-8")).hexdigest()
