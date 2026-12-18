"""JS 引擎冒烟测试：确认站点 JS 的 md5 / RC4 / 映射表在 Node 里算得对。"""
import hashlib

import pytest

from crawler import js_engine
from lab.assets_loader import asset_path, load_span_map, rc4_crypt


def test_runtime_is_node():
    assert "Node" in js_engine.runtime_name()


def test_span_map_js():
    src = asset_path("span_map.js").read_text(encoding="utf-8")
    mapping = js_engine.call_source(src, "getSpanMap")
    assert mapping == load_span_map()
    assert sorted(mapping.values()) == list("0123456789")


@pytest.mark.parametrize("text", ["", "abc", "page=1&ts=1700000000000", "中文签名-爬虫"])
def test_md5_js_matches_hashlib(text):
    src = asset_path("sign.js").read_text(encoding="utf-8")
    out = js_engine.call_source(src, "telegraphSign", 3, text)
    expect = hashlib.md5(
        f"app=CailianpressWeb&os=web&page=3&sv=8.4.6&ts={text}&key=cls_lab_demo_key".encode("utf-8")
    ).hexdigest()
    assert out == expect
    assert len(out) == 32


def test_rc4_roundtrip_js_and_python():
    src = asset_path("crypto.js").read_text(encoding="utf-8")
    plain = "第一章 星海拾遗\n\n夜色像一层薄薄的盐，落在旧港口的铁皮屋顶上。"
    key = "k_7f3a9c21"
    cipher = rc4_crypt(key, plain)  # 站点侧（Python）加密
    decrypted = js_engine.call_source(src, "chpDecrypt", cipher, key)
    assert decrypted == plain


def test_js_can_reject_wrong_key():
    src = asset_path("crypto.js").read_text(encoding="utf-8")
    cipher = rc4_crypt("right-key", "hello")
    assert js_engine.call_source(src, "chpDecrypt", cipher, "wrong-key") != "hello"
