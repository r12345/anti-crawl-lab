"""政务门户 Spider：列表 -> 详情。

这条链路要过四道反爬：
1. UA 校验：Scrapy 默认 UA 直接 403 -> RandomUserAgentMiddleware 随机浏览器 UA；
2. Referer 校验：详情页要求 Referer 必须是列表页 -> follow 时显式带上；
3. 每出口 IP 限速 8 req/s -> 代理池 + 429 换代理重试；
4. 数字全部是 <span class="d" data-k="xx"></span> 占位 -> 执行站点 span_map.js 拿到映射再还原。
"""
from __future__ import annotations

import scrapy

from crawler.items import build_item
from crawler.js_engine import call_source
from crawler.parsers import (
    clean_text,
    parse_publish_time,
    parse_source,
    parse_views,
    restore_spans,
)


class GovNewsSpider(scrapy.Spider):
    name = "gov_news"

    @classmethod
    def from_crawler(cls, crawler, *args, **kwargs):
        spider = super().from_crawler(crawler, *args, **kwargs)
        spider.base_url = crawler.settings.get("LAB_BASE_URL", "http://127.0.0.1:8100").rstrip("/")
        return spider

    def __init__(self, max_pages=None, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.max_pages = int(max_pages) if max_pages else 3
        self.span_map: dict[str, str] | None = None

    async def start(self):
        """Scrapy 2.13+ 的入口（async generator）。"""
        for request in self._initial_requests():
            yield request

    def start_requests(self):
        """Scrapy < 2.13 的入口；2.13+ 已移除该方法，保留用于兼容旧版本。"""
        return self._initial_requests()

    def _initial_requests(self):
        # 先把站点 JS 拉下来执行，拿到占位符映射；映射没拿到就不发列表请求
        yield scrapy.Request(
            f"{self.base_url}/assets/span_map.js",
            callback=self.parse_span_map,
            headers={"Referer": f"{self.base_url}/gov/list?page=1"},
            dont_filter=True,
        )

    def parse_span_map(self, response):
        # 站点 JS 是映射的唯一真源：直接执行 JS 取字典，而不是用正则去抠 key
        self.span_map = call_source(response.text, "getSpanMap")
        self.logger.info("span map loaded: %d keys", len(self.span_map))
        for page in range(1, self.max_pages + 1):
            yield scrapy.Request(
                f"{self.base_url}/gov/list?page={page}",
                callback=self.parse_list,
                headers={"Referer": f"{self.base_url}/gov/"},
                dont_filter=True,
            )

    def parse_list(self, response):
        for li in response.xpath('//ul[@class="news-list"]/li'):
            href = li.xpath("./a/@href").get()
            if not href:
                continue
            yield response.follow(
                href,
                callback=self.parse_detail,
                headers={"Referer": response.url},  # 详情页校验 Referer
            )

    def parse_detail(self, response):
        news_id = response.url.rstrip("/").rsplit("/", 1)[-1]
        title = response.xpath('//h1[@class="article-title"]/text()').get() or ""

        meta_html = response.xpath('//div[@class="article-meta"]').get() or ""
        meta_text = restore_spans(meta_html, self.span_map or {})

        paragraphs = [
            restore_spans(p, self.span_map or {})
            for p in response.xpath('//div[@class="article-content"]/p').getall()
        ]
        content = clean_text("\n".join(paragraphs))

        yield build_item(
            source="gov_news",
            source_id=news_id,
            url=response.url,
            title=clean_text(title),
            content=content,
            publish_time=parse_publish_time(meta_text),
            extra={
                "views": parse_views(meta_text),
                "origin_source": parse_source(meta_text),
                "anti_crawl": ["ua_check", "referer_check", "ip_rate_limit", "span_obfuscation"],
            },
        )
