"""一键启动靶场：uvicorn 起 FastAPI 服务 + 若干本地正向代理。

用法：
    python -m scripts.run_lab                       # 127.0.0.1:8100 + 8101/8102/8103 三个好代理 + 8199 一个坏代理
    python -m scripts.run_lab --port 8123 --proxy-ports 8131,8132,8133,8139 --advertise-host 127.0.0.1
    python -m scripts.run_lab --host 0.0.0.0 --advertise-host lab   # docker-compose 内使用
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description="启动 anti-crawl-lab 靶场")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8100)
    parser.add_argument("--advertise-host", default="127.0.0.1", help="写进代理池 API 的主机名（容器里填服务名）")
    parser.add_argument(
        "--proxy-ports",
        default="8101,8102,8103,8199",
        help="逗号分隔，最后一个端口作为「故障代理」固定返回 502",
    )
    parser.add_argument("--no-proxies", action="store_true", help="只起 HTTP 服务，不起代理")
    parser.add_argument("--log-level", default="warning")
    return parser.parse_args(argv)


def main(argv=None) -> int:
    args = parse_args(argv)

    proxies = []
    proxy_urls: list[str] = []
    if not args.no_proxies:
        from lab.proxy import ProxyServer

        ports = [int(p) for p in args.proxy_ports.split(",") if p.strip()]
        for idx, port in enumerate(ports, start=1):
            broken = idx == len(ports) and len(ports) > 1
            srv = ProxyServer(port, proxy_id=idx, broken=broken).start()
            proxies.append(srv)
            proxy_urls.append(f"http://{args.advertise_host}:{port}")

    os.environ["LAB_PROXY_URLS"] = json.dumps(proxy_urls)

    import uvicorn

    uvicorn.run("lab.app:app", host=args.host, port=args.port, log_level=args.log_level, access_log=False)
    for srv in proxies:
        srv.stop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
