"""执行站点 JS 的统一入口（PyExecJS + Node）。

反爬对抗里最容易踩的坑是「在 Python 里把算法重写一遍」：站点一换盐、换字段顺序、
换加密库就得跟着改。这里统一把站点 JS 取下来直接交给 JS 引擎跑：

    call_source(js_text, "getSpanMap")              # 拿占位符映射表
    call_asset(url, "chpDecrypt", cipher, key)      # 解密章节正文
    call_asset(url, "telegraphSign", page, ts)      # 算 webpack 里的 sign

PyExecJS 需要本机有 Node.js（CI 与 Dockerfile 里都装了 nodejs）。
"""
from __future__ import annotations

import hashlib
import os
from pathlib import Path

# PyExecJS 在 Windows 上靠 PATHEXT 把 "node" 拼成 "node.exe"；某些精简环境（例如
# git-bash 直接拉起的 Python）没有该环境变量，会在 import 阶段就判定 Node 不可用。
# 必须在 import execjs 之前补默认值。
os.environ.setdefault("PATHEXT", ".COM;.EXE;.BAT;.CMD")

import httpx  # noqa: E402
import execjs  # noqa: E402

DEFAULT_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
    )
}

_contexts: dict[str, execjs.compiler.Program] = {}
_sources: dict[str, str] = {}


def runtime_name() -> str:
    return execjs.get().name


def _context(source: str):
    key = hashlib.sha1(source.encode("utf-8")).hexdigest()
    ctx = _contexts.get(key)
    if ctx is None:
        ctx = execjs.compile(source)
        _contexts[key] = ctx
    return ctx


def call_source(source: str, func: str, *args):
    """在给定 JS 源码上调用全局函数 func(*args)。"""
    return _context(source).call(func, *args)


def fetch_source(url: str, timeout: float = 10.0) -> str:
    """把站点 JS 文件抓下来并缓存（对应逆向时把 bundle 另存到本地）。"""
    if url not in _sources:
        resp = httpx.get(url, timeout=timeout, headers=DEFAULT_HEADERS, trust_env=False)
        resp.raise_for_status()
        _sources[url] = resp.text
    return _sources[url]


def call_asset(url: str, func: str, *args):
    """抓站点 JS 并调用其全局函数。"""
    return call_source(fetch_source(url), func, *args)


def load_local(path: str | Path) -> str:
    return Path(path).read_text(encoding="utf-8")


def clear_cache() -> None:
    _contexts.clear()
    _sources.clear()
