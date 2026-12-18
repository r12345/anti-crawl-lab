"""小说站 Spider：POST /api/getchptkey 换 key -> GET /api/getchpcontent 取 RC4 密文 -> execjs 调站点 crypto.js 解密。

反爬点：
- 正文不直接给，必须带 60s 有效期的 key 才能取密文；
- 密文是 base64 的 RC4，密钥就是 key；
- 解密逻辑只在站点 crypto.js 里 -> 直接取 JS 喂给 execjs，不在 Python 里重写算法。
"""
from __future__ import annotations

import json
from urllib.parse import quote

import scrapy

from crawler.items import build_item
from crawler.js_engine import call_asset
from crawler.parsers import clean_text


class NovelSpider(scrapy.Spider):
    name = "novel"

    @classmethod
    def from_crawler(cls, crawler, *args, **kwargs):
        spider = super().from_crawler(crawler, *args, **kwargs)
        spider.base_url = crawler.settings.get("LAB_BASE_URL", "http://127.0.0.1:8100").rstrip("/")
        return spider

    async def start(self):
        """Scrapy 2.13+ 的入口（async generator）。"""
        for request in self._initial_requests():
            yield request

    def start_requests(self):
        """Scrapy < 2.13 的入口；2.13+ 已移除该方法，保留用于兼容旧版本。"""
        return self._initial_requests()

    def _initial_requests(self):
        yield scrapy.Request(
            f"{self.base_url}/novel/books",
            callback=self.parse_books,
            headers={"Referer": f"{self.base_url}/novel/"},
            dont_filter=True,
        )

    def parse_books(self, response):
        data = json.loads(response.text)
        for book in data["books"]:
            for chapter in range(1, int(book["chapters"]) + 1):
                payload = json.dumps({"book_id": book["id"], "chapter_id": chapter})
                yield scrapy.Request(
                    f"{self.base_url}/api/getchptkey",
                    method="POST",
                    body=payload,
                    headers={
                        "Content-Type": "application/json",
                        "Referer": f"{self.base_url}/novel/{book['id']}",
                    },
                    callback=self.parse_key,
                    meta={"book": book, "chapter": chapter},
                    dont_filter=True,
                )

    def parse_key(self, response):
        if response.status != 200:
            self.logger.error("getchptkey failed: %s %s body=%r", response.status, response.url, response.text[:160])
            return
        key = json.loads(response.text)["key"]
        book = response.meta["book"]
        chapter = response.meta["chapter"]
        url = (
            f"{self.base_url}/api/getchpcontent"
            f"?book_id={book['id']}&chapter_id={chapter}&key={quote(key)}"
        )
        yield scrapy.Request(
            url,
            callback=self.parse_content,
            headers={"Referer": f"{self.base_url}/novel/{book['id']}"},
            meta={"book": book, "chapter": chapter, "chapter_key": key},
            dont_filter=True,
        )

    def parse_content(self, response):
        if response.status != 200:
            self.logger.error("getchpcontent failed: %s %s body=%r", response.status, response.url, response.text[:200])
            return
        data = json.loads(response.text)
        book = response.meta["book"]
        chapter = response.meta["chapter"]
        key = response.meta["chapter_key"]

        # 站点 JS 直接跑：把页面引用的 crypto.js 抓下来喂给 execjs
        plain = call_asset(f"{self.base_url}/assets/crypto.js", "chpDecrypt", data["cipher"], key)
        content = clean_text(plain)

        yield build_item(
            source="novel",
            source_id=f"{book['id']}-{chapter:03d}",
            url=response.url.split("&key=")[0],  # 不把临时 key 写进落库 url
            title=f"《{data.get('book_title', book['title'])}》{data['title']}",
            content=content,
            publish_time=None,
            extra={
                "book_id": book["id"],
                "chapter_id": chapter,
                "words": data.get("words"),
                "algo": data.get("algo"),
                "decrypted": True,
                "anti_crawl": ["ua_check", "key_ttl", "rc4_cipher"],
            },
        )
