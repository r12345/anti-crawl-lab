"""快讯 Spider：webpack bundle 里的 sign 参数 + ts 时间戳窗口校验。

站点把「md5 模块 + 签名模块」打成 webpack bundle，sign = md5(app=..&os=..&page=..&sv=..&ts=..&key=..)。
这里不重写拼接规则，直接用 execjs 执行站点 sign.js 导出的 telegraphSign(page, ts)，
所以站点换盐、换字段顺序时爬虫不用改。
"""
from __future__ import annotations

import json
import time

import scrapy

from crawler.items import build_item
from crawler.js_engine import call_asset
from crawler.parsers import clean_text


class ClsNewsSpider(scrapy.Spider):
    name = "cls_news"

    @classmethod
    def from_crawler(cls, crawler, *args, **kwargs):
        spider = super().from_crawler(crawler, *args, **kwargs)
        spider.base_url = crawler.settings.get("LAB_BASE_URL", "http://127.0.0.1:8100").rstrip("/")
        return spider

    def __init__(self, max_pages=None, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.max_pages = int(max_pages) if max_pages else 5

    async def start(self):
        """Scrapy 2.13+ 的入口（async generator）。"""
        for request in self._initial_requests():
            yield request

    def start_requests(self):
        """Scrapy < 2.13 的入口；2.13+ 已移除该方法，保留用于兼容旧版本。"""
        return self._initial_requests()

    def _initial_requests(self):
        sign_js = f"{self.base_url}/assets/sign.js"
        for page in range(1, self.max_pages + 1):
            ts = int(time.time() * 1000)
            sign = call_asset(sign_js, "telegraphSign", page, ts)
            yield scrapy.Request(
                f"{self.base_url}/cls/telegraph?page={page}&ts={ts}&sign={sign}",
                callback=self.parse,
                headers={"Referer": f"{self.base_url}/cls/"},
                dont_filter=True,
            )

    def parse(self, response):
        if response.status != 200:
            self.logger.error("telegraph failed: %s %s", response.status, response.url)
            return
        data = json.loads(response.text)
        for it in data.get("items", []):
            content = clean_text(it.get("content", ""))
            head = content.split("】", 1)[0].lstrip("【") if "】" in content else content
            yield build_item(
                source="cls_news",
                source_id=str(it["id"]),
                url=f"{self.base_url}/cls/telegraph/{it['id']}",
                title=head[:80],
                content=content,
                publish_time=(it.get("ctime") or "")[:16],
                extra={
                    "stocks": it.get("stocks", []),
                    "anti_crawl": ["ua_check", "webpack_sign", "ts_window"],
                },
            )
