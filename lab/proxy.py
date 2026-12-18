"""轻量 HTTP 正向代理，用来给爬虫模拟多条出口 IP。

- 每个代理给转发出去的请求打上 `X-Forwarded-For: 10.0.0.{id}`，靶场按这个值做每 IP 限速；
- `broken=True` 的代理固定返回 502，用来演示代理池的「失败 3 次淘汰」。

实现细节（踩过的坑）：
- 一定要先把请求体按 Content-Length 读干净，再决定返回 502 还是转发。
  否则 keep-alive 连接上残留的请求体会粘到下一条请求行前面，导致下一个请求被解析成 400；
- 返回 502 / 400 时主动 `Connection: close`，别让客户端复用一条状态不明的连接。

只支持 http 绝对 URI 的 GET / POST，够靶场用；生产里应换成 Squid / 隧道代理 / 隧道池。
"""
from __future__ import annotations

import http.client
import logging
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

logger = logging.getLogger("lab.proxy")

_SKIP_REQUEST_HEADERS = {
    "proxy-connection",
    "host",
    "connection",
    "content-length",
    "proxy-authorization",
}


class _ProxyHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "lab-proxy/1.0"

    def log_message(self, fmt, *args):  # 静音访问日志
        return

    def do_GET(self):
        self._forward("GET")

    def do_POST(self):
        self._forward("POST")

    def _send_json(self, status: int, body: bytes, close: bool = False) -> None:
        if close:
            self.close_connection = True
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        if close:
            self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(body)

    def _forward(self, method: str) -> None:
        srv = self.server

        # 先把请求体读干净（无论后续是否转发），避免 keep-alive 连接上残留字节污染下一条请求
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length) if length else None

        if getattr(srv, "broken", False):
            self._send_json(502, b'{"detail":"upstream proxy unavailable"}', close=True)
            return

        u = urlsplit(self.path)
        if not u.scheme or not u.hostname:
            logger.warning("proxy#%s got non-absolute request target: %r", getattr(srv, "proxy_id", "?"), self.path[:120])
            self._send_json(400, b'{"detail":"proxy expects absolute URI"}', close=True)
            return

        headers = {k: v for k, v in self.headers.items() if k.lower() not in _SKIP_REQUEST_HEADERS}
        headers["X-Forwarded-For"] = f"10.0.0.{srv.proxy_id}"
        headers["X-Proxy-Id"] = str(srv.proxy_id)
        if body is not None:
            headers["Content-Length"] = str(len(body))

        path = u.path or "/"
        if u.query:
            path += "?" + u.query

        conn = http.client.HTTPConnection(u.hostname, u.port or 80, timeout=15)
        try:
            conn.request(method, path, body=body, headers=headers)
            resp = conn.getresponse()
            data = resp.read()
        except Exception:  # noqa: BLE001
            self._send_json(502, b'{"detail":"bad gateway from proxy"}', close=True)
            return
        finally:
            conn.close()

        if resp.status >= 400:
            logger.warning(
                "proxy#%s upstream %s %s -> %s %s",
                getattr(srv, "proxy_id", "?"), method, path[:80], resp.status, resp.reason,
            )

        self.send_response(resp.status)
        for k, v in resp.getheaders():
            if k.lower() in ("content-length", "transfer-encoding", "connection"):
                continue
            self.send_header(k, v)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


class ProxyServer:
    """在后台线程里跑一个正向代理。"""

    def __init__(self, port: int, proxy_id: int, broken: bool = False, host: str = "127.0.0.1") -> None:
        self.port = port
        self.proxy_id = proxy_id
        self.broken = broken
        self._httpd = ThreadingHTTPServer((host, port), _ProxyHandler)
        self._httpd.daemon_threads = True
        self._httpd.proxy_id = proxy_id
        self._httpd.broken = broken
        self._thread = threading.Thread(
            target=self._httpd.serve_forever, kwargs={"poll_interval": 0.1}, daemon=True
        )

    @property
    def url(self) -> str:
        host, port = self._httpd.server_address[:2]
        return f"http://{host}:{port}"

    def start(self) -> "ProxyServer":
        self._thread.start()
        return self

    def stop(self) -> None:
        self._httpd.shutdown()
        self._httpd.server_close()
