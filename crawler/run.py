"""一键跑完整条采集链路并输出报告。

用法：
    python -m scripts.run_lab                # 终端 A：启动靶场
    python -m crawler.run                    # 终端 B：跑 3 个 Spider + 滑块通道
    python -m crawler.run --spawn-lab        # 或者一条命令：自动拉起靶场 -> 采集 -> 输出统计

产物：
    data/items.jsonl      统一落库的采集结果（JSONL，一行一条）
    data/run_report.json  每个 Spider 的请求数、状态码分布、代理池轮换/淘汰统计
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("SCRAPY_SETTINGS_MODULE", "crawler.settings")

import httpx  # noqa: E402
from scrapy import signals  # noqa: E402
from scrapy.crawler import CrawlerProcess  # noqa: E402
from scrapy.utils.project import get_project_settings  # noqa: E402

from crawler.captcha import solve_slider  # noqa: E402
from crawler.items import build_item  # noqa: E402
from crawler.pipelines import store_items_directly  # noqa: E402
from crawler.spiders.cls_news import ClsNewsSpider  # noqa: E402
from crawler.spiders.gov_news import GovNewsSpider  # noqa: E402
from crawler.spiders.novel import NovelSpider  # noqa: E402
from crawler.storage import summarize  # noqa: E402

SPIDER_CLASSES = {
    "gov_news": GovNewsSpider,
    "novel": NovelSpider,
    "cls_news": ClsNewsSpider,
}

_PICK_EXACT = {
    "item_scraped_count",
    "item_dropped_count",
    "request_count",
    "response_received_count",
    "finish_reason",
    "elapsed_time_seconds",
    "downloader/request_count",
    "downloader/response_count",
    "log_count/ERROR",
}
_PICK_PREFIX = (
    "proxy_pool/",
    "downloader/response_status_count/",
    "item_dropped_reason/",
)


def pick_stats(stats: dict) -> dict:
    out: dict = {}
    for key, value in stats.items():
        if key in _PICK_EXACT or key.startswith(_PICK_PREFIX):
            out[key] = round(value, 3) if isinstance(value, float) else value
    return dict(sorted(out.items()))


def wait_health(base_url: str, timeout: float = 25.0) -> None:
    deadline = time.time() + timeout
    last_err: Exception | None = None
    while time.time() < deadline:
        try:
            resp = httpx.get(base_url + "/health", timeout=1.5, trust_env=False)
            if resp.status_code == 200:
                return
        except Exception as exc:  # noqa: BLE001
            last_err = exc
        time.sleep(0.25)
    raise RuntimeError(f"lab not ready at {base_url}: {last_err}")


def spawn_lab(base_url: str) -> subprocess.Popen:
    parsed = urlparse(base_url)
    port = parsed.port or 8100
    proxy_ports = [port + 1, port + 2, port + 3, port + 99]
    cmd = [
        sys.executable,
        "-m",
        "scripts.run_lab",
        "--port",
        str(port),
        "--proxy-ports",
        ",".join(str(p) for p in proxy_ports),
    ]
    return subprocess.Popen(
        cmd,
        cwd=str(ROOT),
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description="运行 anti-crawl-lab 采集链路")
    parser.add_argument("--base-url", default=os.getenv("LAB_BASE_URL", "http://127.0.0.1:8100"))
    parser.add_argument("--spiders", default="gov_news,novel,cls_news", help="逗号分隔：gov_news,novel,cls_news")
    parser.add_argument("--skip-captcha", action="store_true", help="不跑滑块验证通道")
    parser.add_argument("--spawn-lab", action="store_true", help="自动启动靶场（结束后关闭）")
    parser.add_argument("--data-file", default=os.getenv("CRAWL_DATA_FILE", str(ROOT / "data" / "items.jsonl")))
    parser.add_argument("--report", default=os.getenv("CRAWL_REPORT_FILE", str(ROOT / "data" / "run_report.json")))
    parser.add_argument("--download-delay", type=float, default=None)
    parser.add_argument("--quiet", action="store_true", help="压制 Scrapy 日志（只保留结果输出）")
    return parser.parse_args(argv)


def main(argv=None) -> int:
    args = parse_args(argv)
    base = args.base_url.rstrip("/")
    data_file = str(Path(args.data_file))
    report_file = str(Path(args.report))
    wanted = [s.strip() for s in args.spiders.split(",") if s.strip()]
    unknown = [s for s in wanted if s not in SPIDER_CLASSES]
    if unknown:
        raise SystemExit(f"unknown spider(s): {', '.join(unknown)}")

    lab_proc: subprocess.Popen | None = None
    if args.spawn_lab:
        lab_proc = spawn_lab(base)

    try:
        wait_health(base)
        settings = get_project_settings()
        settings.set("LAB_BASE_URL", base, priority="cmdline")
        settings.set("PROXY_API_URL", f"{base}/proxy/pool", priority="cmdline")
        settings.set("DATA_FILE", data_file, priority="cmdline")
        if args.download_delay is not None:
            settings.set("DOWNLOAD_DELAY", args.download_delay, priority="cmdline")
        if args.quiet:
            settings.set("LOG_LEVEL", "WARNING", priority="cmdline")
            settings.set("TELNETCONSOLE_ENABLED", False, priority="cmdline")

        spider_stats: dict[str, dict] = {}
        if wanted:
            process = CrawlerProcess(settings)
            def _on_closed(spider, reason):
                spider_stats[spider.name] = pick_stats(spider.crawler.stats.get_stats())

            for name in wanted:
                crawler = process.create_crawler(SPIDER_CLASSES[name])
                crawler.signals.connect(_on_closed, signal=signals.spider_closed)
                process.crawl(crawler)
            process.start()

        captcha_info: dict | None = None
        if not args.skip_captcha:
            res = solve_slider(base)
            items = [
                build_item(
                    source="captcha_gate",
                    source_id=f"cap-{it['id']}",
                    url=f"{base}/captcha/data",
                    title=it["title"],
                    content=f"{it['title']}｜{it['region']}｜预算 {it['amount']} 万元",
                    extra={
                        "region": it["region"],
                        "amount": it["amount"],
                        "anti_crawl": ["slider_captcha", "trail_check", "token_gate"],
                    },
                )
                for it in res["items"]
            ]
            stored = store_items_directly(
                items,
                data_file,
                settings.get("MONGO_URI") or "",
                settings.get("MONGO_DB", "anti_crawl_lab"),
            )
            captcha_info = {
                "offset": res["offset"],
                "match_residual": res["score"],
                "elapsed_ms": res["elapsed_ms"],
                "fetched": len(items),
                "stored": stored,
            }

        summary = summarize(data_file)
        report = {
            "base_url": base,
            "spiders": spider_stats,
            "captcha": captcha_info,
            "summary": summary,
        }
        Path(report_file).parent.mkdir(parents=True, exist_ok=True)
        Path(report_file).write_text(json.dumps(report, ensure_ascii=False, indent=2, default=str), encoding="utf-8")

        print("\n================ 采集结果 ================")
        for name, st in spider_stats.items():
            print(
                f"[{name}] 入库 {st.get('item_scraped_count', 0)} 条 | 请求 {st.get('downloader/request_count', st.get('request_count', 0))} | "
                f"200={st.get('downloader/response_status_count/200', 0)} "
                f"429={st.get('downloader/response_status_count/429', 0)} "
                f"502={st.get('downloader/response_status_count/502', 0)} | "
                f"换代理 {st.get('proxy_pool/rotations', 0)} 次 | 淘汰代理 {st.get('proxy_pool/evictions', 0)} 个"
            )
        if captcha_info:
            print(
                f"[captcha_gate] 缺口 x={captcha_info['offset']} 残差={captcha_info['match_residual']} "
                f"拖动耗时={captcha_info['elapsed_ms']}ms 取数 {captcha_info['fetched']} 条 新入库 {captcha_info['stored']} 条"
            )
        print(
            f"[落库] 共 {summary['total']} 条 / 去重键 {summary['unique']} 个 -> {summary['file']}"
        )
        for src, st in summary["by_source"].items():
            print(f"       - {src}: {st['count']} 条，平均正文 {st['avg_chars']} 字")
        print(f"[报告] {report_file}\n")
        return 0
    finally:
        if lab_proc is not None:
            lab_proc.terminate()
            try:
                lab_proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                lab_proc.kill()


if __name__ == "__main__":
    raise SystemExit(main())
