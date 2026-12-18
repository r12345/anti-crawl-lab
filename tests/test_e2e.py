"""端到端测试：对靶场跑完整采集链路，校验入库数量、内容质量、代理池统计与断点去重。"""
from __future__ import annotations

import json
import re
import subprocess
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _read_items(data_file: Path) -> list[dict]:
    return [json.loads(line) for line in data_file.read_text(encoding="utf-8").splitlines() if line.strip()]


def _run_crawl(lab, data_file: Path, report_file: Path) -> subprocess.CompletedProcess:
    cmd = [
        sys.executable, "-m", "crawler.run",
        "--base-url", lab["base_url"],
        "--data-file", str(data_file),
        "--report", str(report_file),
        "--download-delay", "0.02",
        "--quiet",
    ]
    proc = subprocess.run(cmd, cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=240)
    assert proc.returncode == 0, f"crawl failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
    return proc


def test_full_pipeline_and_resume_dedupe(lab, tmp_path):
    data_file = tmp_path / "items.jsonl"
    report_file = tmp_path / "run_report.json"

    # ---------- 第一遍：全量采集 ----------
    _run_crawl(lab, data_file, report_file)
    items = _read_items(data_file)
    counts = Counter(it["source"] for it in items)
    assert counts == {"gov_news": 30, "novel": 18, "cls_news": 45, "captcha_gate": 5}
    assert len(items) == 98
    assert len({it["item_key"] for it in items}) == 98  # 无重复

    # 政务：占位 span 全部还原，时间/浏览量解析正确
    gov = [it for it in items if it["source"] == "gov_news"]
    assert all(re.match(r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}$", it["publish_time"]) for it in gov)
    assert all(isinstance(it["extra"]["views"], int) and it["extra"]["views"] > 0 for it in gov)
    assert all("data-k" not in it["content"] and "span" not in it["content"] for it in gov)
    assert any(ch.isdigit() for it in gov for ch in it["content"])  # 正文里的数字也还原了
    assert sum(len(it["content"]) for it in gov) / len(gov) > 180

    # 小说：解密后的正文没有乱码且长度正常，18 个章节不重样
    novel = [it for it in items if it["source"] == "novel"]
    assert all(it["extra"]["decrypted"] and len(it["content"]) > 200 for it in novel)
    assert all("\ufffd" not in it["content"] for it in novel)
    assert len({(it["extra"]["book_id"], it["extra"]["chapter_id"]) for it in novel}) == 18
    assert all(isinstance(it["extra"]["words"], int) for it in novel)

    # 快讯：webpack sign 通过，45 条全量
    cls = [it for it in items if it["source"] == "cls_news"]
    assert all(it["content"].startswith("【") and it["title"] for it in cls)
    assert len({it["source_id"] for it in cls}) == 45

    # 滑块通道：通过验证后拿到 5 条
    cap = [it for it in items if it["source"] == "captcha_gate"]
    assert len(cap) == 5 and all(it["extra"]["amount"] > 0 for it in cap)

    report = json.loads(report_file.read_text(encoding="utf-8"))
    assert report["captcha"]["stored"] == 5
    assert report["captcha"]["match_residual"] < 2.0
    for name in ("gov_news", "novel", "cls_news"):
        st = report["spiders"][name]
        assert st["item_scraped_count"] == counts[name]
        assert st.get("downloader/response_status_count/400", 0) == 0
        assert st.get("downloader/response_status_count/403", 0) == 0
    total_rotations = sum(st.get("proxy_pool/rotations", 0) for st in report["spiders"].values())
    total_evictions = sum(st.get("proxy_pool/evictions", 0) for st in report["spiders"].values())
    assert total_rotations >= 1, "坏代理应该触发至少一次换代理重试"
    assert total_evictions >= 1, "坏代理失败 3 次后应被淘汰"
    assert report["summary"]["total"] == 98 and report["summary"]["unique"] == 98

    # ---------- 第二遍：同一数据文件，全部命中去重（断点续爬不重复） ----------
    _run_crawl(lab, data_file, report_file)
    items2 = _read_items(data_file)
    assert len(items2) == 98
    report2 = json.loads(report_file.read_text(encoding="utf-8"))
    assert all(report2["spiders"][n].get("item_scraped_count", 0) == 0 for n in ("gov_news", "novel", "cls_news"))
    assert report2["captcha"]["stored"] == 0
    assert report2["spiders"]["gov_news"]["item_dropped_count"] > 0
