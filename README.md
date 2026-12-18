# anti-crawl-lab

**多源采集与反爬逆向演练系统**：一套**自建反爬靶场**（FastAPI）＋一套**真实可跑的 Scrapy 采集链路**，把「代理池中间件、占位 span 还原、章节加密解密、webpack sign、滑块验证码、断点去重」做成**可复现、可断言、可量化**的工程，而不是零散的脚本片段。

> ⚠️ 合规说明：`lab/` 是本地自建的模拟站点，数据全部由 `lab/dataset.py` 确定性生成，**不针对任何真实网站**；做真实项目时请遵守目标站 robots.txt、控制速率、优先使用官方 API/开放数据。

<p align="center">
  <img alt="Python" src="https://img.shields.io/badge/Python-3.10%2B-3776AB">
  <img alt="Scrapy" src="https://img.shields.io/badge/Scrapy-2.11%2B-60B044">
  <img alt="FastAPI" src="https://img.shields.io/badge/FastAPI-lab-009688">
  <img alt="tests" src="https://img.shields.io/badge/tests-39%20passed-brightgreen">
</p>

---

## 1. 实测数据（本机真实跑出来的）

| 指标 | 结果 | 复现方式 |
| --- | --- | --- |
| 一轮全量采集 | **98 条**：政务 30 ・ 小说 18 章 ・ 快讯 45 ・ 滑块通道 5 | `python -m crawler.run --spawn-lab` |
| 断点去重 | 同一数据文件再跑一遍：**新入库 0 条**，文件仍是 98 行 | 同上再执行一次 |
| 直连单出口（8 req/s 限速） | 120 请求 **64 成功 / 53.3%**，429 共 56 次，p50 4.6 ms | `python -m scripts.benchmark` |
| 3 代理轮换（同速率） | 120 请求 **120 成功 / 100%**，429 共 **0** 次，p50 10.2 ms | 同上 |
| 坏代理淘汰 | 失败 3 次即淘汰，请求自动换代理重试，**0 条丢失** | 采集报告 `proxy_pool/evictions = 1` |
| 滑块缺口识别 | 15 轮随机挑战 **15/15 命中**，匹配残差 0.25–0.31，模拟拖动耗时 340–640 ms | `pytest tests/test_captcha.py` |
| 自动化测试 | **41 passed**（单元 + 靶场集成 + 端到端 + 断点续跑去重） | `pytest -q` |

对照实验原始输出（`data/benchmark.json`，3 线程、每线程请求后 sleep 0.22s，约 13 req/s）：

```text
模式            成功/总数   成功率   429   尝试速率(req/s)   p50(ms)  p95(ms)
直连单出口      64/120      53.3%   56     13.2              4.6      7.4
3代理轮换       120/120     100.0%   0     12.4             10.2     36.0
```

> 结论：限制是**按出口 IP** 计的。直连时超出 8 req/s 的部分直接被 429 打回；接入 3 个出口后同样的请求速率全数通过，代价只是多了一跳代理延迟。

---

## 2. 架构

```mermaid
flowchart LR
  subgraph LAB["lab/ 自建反爬靶场（FastAPI + 本地正向代理）"]
    A1["政务门户 /gov/*<br/>UA+Referer 校验・占位 span・每 IP 限速 8 req/s"]
    A2["小说站 /novel/* + /api/*<br/>RC4 密文・getchptkey 换 60s 临时 key"]
    A3["快讯 /cls/telegraph<br/>webpack sign + ts 窗口校验"]
    A4["滑块 /captcha/*<br/>压暗洞口・轨迹校验・token 门禁"]
    A5["/proxy/pool<br/>3 好代理 + 1 故障代理"]
    P1["本地正向代理 ×3<br/>X-Forwarded-For: 10.0.0.x"]
    P4["故障代理 ×1<br/>固定 502"]
  end

  subgraph CRAWLER["crawler/ Scrapy 采集链路"]
    M1["RandomUserAgentMiddleware<br/>随机浏览器 UA"]
    M2["ProxyPoolMiddleware<br/>429/502 自动换代理重试"]
    PP["ProxyPool<br/>失败 3 次淘汰・可用不足 3 个刷新"]
    S1["GovNewsSpider<br/>列表 → 详情"]
    S2["NovelSpider<br/>换 key → 取密文 → 解密"]
    S3["ClsNewsSpider<br/>算 sign → 翻页"]
    JS["js_engine<br/>execjs + Node 直接跑站点 JS"]
    CAP["滑块求解器<br/>亮度归一化模板匹配 + 拟人轨迹"]
    PIPE["Pipeline：Clean → Dedupe → Storage<br/>JSONL / MongoDB / Redis"]
  end

  M1 --> M2
  M2 --> PP
  PP --> A5
  M2 --> P1 --> LAB
  S1 --> PIPE
  S2 --> PIPE
  S2 --> JS
  S3 --> PIPE
  S3 --> JS
  S1 --> JS
  CAP --> A4
  CAP --> PIPE
```

---

## 3. 反爬对抗清单（靶场给什么 → 爬虫怎么破 → 代码在哪）

| # | 靶场模拟的反爬手段 | 爬虫侧解法 | 关键代码 |
| --- | --- | --- | --- |
| 1 | UA 校验：`Scrapy/*`、`python-requests/*`、`curl/*` 直接 403 | 请求中间件随机切换浏览器 UA | `crawler/middlewares.py::RandomUserAgentMiddleware` |
| 2 | Referer 校验：详情页要求来自列表页 | `response.follow(..., headers={"Referer": ...})` 显式带 Referer | `crawler/spiders/gov_news.py::parse_list` |
| 3 | 数字混淆：发布时间/浏览量/正文数字全是 `<span class="d" data-k="s3"></span>` 占位 | 执行站点 `span_map.js` 导出映射，lxml 还原占位节点 | `crawler/spiders/gov_news.py::parse_span_map`、`crawler/parsers.py::restore_spans` |
| 4 | 按出口 IP 限速 8 req/s，超限 429 + `Retry-After` | 代理池中间件：**429 不走默认重试**（那只会在同一 IP 上硬撞），而是让该出口冷却、按 `Retry-After` 异步退避并换一个出口重试，单请求最多换 6 次；429 **不计入代理失败淘汰** | `crawler/middlewares.py::ProxyPoolMiddleware` |
| 5 | 代理池 API 里混了 1 个故障代理（固定 502） | 自写代理池：随机取用、502/连接异常失败 3 次淘汰、可用不足 3 个自动刷新、成功一次抵消一次失败、并发加锁 | `crawler/proxy_pool.py` |
| 6 | 章节正文 RC4 加密：先 `POST /api/getchptkey` 换 60s 有效 key，再 `GET /api/getchpcontent` 取 base64 密文，无 key 422 / 假 key 403 | Scrapy 链式请求（POST → GET），密文交给站点 `crypto.js` 的 `chpDecrypt` 解密 | `crawler/spiders/novel.py`、`lab/assets/crypto.js` |
| 7 | 快讯接口 `sign`：md5 被 webpack 打成 bundle，且 `ts` 只有 60s 窗口，错签/过期都 403 | 不重写拼接规则，execjs 直接调 bundle 导出的 `telegraphSign(page, ts)` | `crawler/spiders/cls_news.py`、`lab/assets/sign.js` |
| 8 | 滑块验证：洞口被压暗（×0.32）、要求拖动轨迹（≥5 点、x/t 非递减、150–5000ms）、坐标误差 ≤4px、错 3 次作废；通过后发 token 才能取数 | 亮度归一化模板匹配找缺口 + ease-out 拟人轨迹 + token 换数据 | `crawler/captcha.py`、`lab/app.py::captcha_verify` |
| 9 | 断点续爬 / 防重复入库 | `item_key = sha1(source:source_id)`；JSONL 启动时回读 key，配 `REDIS_URL` 用 `SADD` 全局去重，配 `MONGO_URI` 用唯一索引幂等 upsert | `crawler/pipelines.py`、`crawler/storage.py` |
| 10 | 统一管道：三条 Spider + 滑块通道共用清洗/去重/落库 | 新增数据源只需加 Spider 与解析器，不改管道 | `crawler/pipelines.py` |

### 两个值得单说的设计

**① 为什么 429 不交给 Scrapy 自带的 RetryMiddleware？**
默认重试只是把同一个请求排队再发一次，代理没变，限速是按出口 IP 算的，重试 10 次还是 429。这里把 429 从 `RETRY_HTTP_CODES` 里拿掉，由 `ProxyPoolMiddleware.process_response` 处理：给被限速的出口打冷却标记（`report_rate_limited`，**不计入失败淘汰**），按响应里的 `Retry-After` 异步退避，再换一个不在冷却期的代理重新调度（`request.replace(meta=..., dont_filter=True)`）。只有 502/503/504/连接异常才算代理故障，累计 3 次才淘汰。

**② 滑块为什么要「亮度归一化」的模板匹配？**
靶场和真实滑块一样，背景图上的缺口是把原图压暗得到的。直接拿拼图块和背景做像素差，最相似的位置反而不是真缺口；这里对每个候选横坐标 $x$ 用最小二乘拟合亮度系数

$$k = \frac{\sum_i \text{bg}_i(x)\cdot p_i}{\sum_i p_i^2}, \qquad \text{score}(x) = \frac{1}{N}\sum_i \left|\text{bg}_i(x) - k\cdot p_i\right|$$

正确位置残差接近 0（实测 0.25–0.31），其余位置 20+，区分度非常大。只依赖 NumPy + Pillow，不需要 OpenCV / ddddocr 模型，17 毫秒左右出结果。

---

## 4. 快速开始

环境：Python 3.10+、Node.js 18+（PyExecJS 需要）。

```bash
pip install -r requirements.txt

# 方式 A：一键（自动拉起靶场 → 3 个 Spider → 滑块通道 → 汇总）
python -m crawler.run --spawn-lab

# 方式 B：分开跑
python -m scripts.run_lab          # 终端 A：靶场 127.0.0.1:8100 + 代理 8101/8102/8103/8199
python -m crawler.run              # 终端 B：采集（产物在 data/items.jsonl、data/run_report.json）

# 只跑某条链路 / 单独验证滑块
python -m crawler.run --spiders novel --skip-captcha
python -m crawler.captcha http://127.0.0.1:8100

# 对照实验：直连 vs 代理池
python -m scripts.benchmark

# 测试
pytest -q
```

输出示例（实测）：

```text
================ 采集结果 ================
[cls_news] 入库 45 条 | 请求 7  | 200=5  429=0 502=2 | 换代理 2 次 | 淘汰代理 0 个
[novel]    入库 18 条 | 请求 40 | 200=37 429=0 502=3 | 换代理 3 次 | 淘汰代理 1 个
[gov_news] 入库 30 条 | 请求 37 | 200=34 429=0 502=3 | 换代理 3 次 | 淘汰代理 1 个
[captcha_gate] 缺口 x=137 残差=0.303 拖动耗时=531ms 取数 5 条 新入库 5 条
[落库] 共 98 条 / 去重键 98 个 -> data/items.jsonl
```

### Docker

```bash
docker compose up --build crawler
# lab（靶场）+ mongo + redis + crawler 四个服务；采集结果挂载到 ./data/items.jsonl
```

---

## 5. 目录结构

```text
anti-crawl-lab/
├── lab/                        # 反爬靶场（只用于本地演练）
│   ├── app.py                  # FastAPI：4 个目标站点 + 代理池 API + 限速/UA/Referer/滑块校验
│   ├── dataset.py              # 确定性生成政务/小说/快讯数据
│   ├── proxy.py                # 轻量 HTTP 正向代理（3 好 + 1 坏）
│   ├── assets_loader.py        # 读站点 JS 映射、RC4 加密、sign 校验
│   └── assets/{span_map,crypto,sign}.js   # 三份「站点 JS」，爬虫侧直接拿去执行
├── crawler/                    # Scrapy 采集链路
│   ├── spiders/{gov_news,novel,cls_news}.py
│   ├── middlewares.py          # 随机 UA + ProxyPoolMiddleware（429/502 换代理）
│   ├── proxy_pool.py           # 代理池：随机取用/失败 3 次淘汰/可用不足刷新
│   ├── js_engine.py            # execjs 执行站点 JS（带上下文缓存）
│   ├── parsers.py              # restore_spans / clean_text / 时间与浏览量解析
│   ├── captcha.py              # 滑块缺口检测 + 拖动轨迹 + 换 token 取数
│   ├── pipelines.py            # Clean → Dedupe → Storage
│   ├── storage.py              # JSONL / MongoDB / 汇总统计
│   ├── settings.py             # 限速、并发、重试、代理池参数
│   └── run.py                  # 一键运行 + 统计报告
├── scripts/
│   ├── run_lab.py              # 启动靶场与代理
│   └── benchmark.py            # 直连 vs 代理池 对照实验
├── tests/                      # 39 个用例：单元 / 靶场集成 / 端到端 / 断点续爬
├── docs/
│   ├── reverse-notes.md        # 四个反爬案例的定位思路与面试追问
│   └── resume-notes.md         # 简历写法与面试速答
├── Dockerfile / docker-compose.yml
└── .github/workflows/ci.yml    # push / PR 自动跑 pytest
```

---

## 6. 从靶场迁移到真实站点

- **换基址**：Spider 的 `base_url` 来自 `LAB_BASE_URL`，解析器只依赖页面结构，适配器式替换即可；
- **JS 逆向**：真实站点的 bundle 用浏览器 DevTools「Search / XHR 断点 / Call Stack」定位加密函数后，保存为 `crawler/js/*.js` 或通过 `js_engine.fetch_source(url)` 拉取，同样用 execjs 调用，不在 Python 里重写算法；
- **限速与代理**：`DOWNLOAD_DELAY`、`CONCURRENT_REQUESTS_PER_DOMAIN`、`PROXY_MAX_FAILURES`、`PROXY_MIN_ALIVE` 都可通过环境变量或 `settings.py` 调整；
- **存储**：`MONGO_URI`、`REDIS_URL` 已接好，`docker-compose.yml` 里直接可用；
- **合规**：真实项目务必先看 `robots.txt` 与站点条款、控制并发、不采集个人隐私与受版权保护内容。

## 7. 可以继续做的扩展

- [ ] 字体反爬：`fontTools` 解析自定义字体 cmap / glyph 轮廓，对比基准字形还原数字（对应简历里的字体反爬场景）
- [ ] `curl_cffi` TLS 指纹伪装（JA3）与 HTTP/2
- [ ] Scrapy 分布式调度：`scrapy-redis` 替换内存队列，多 Worker 共享指纹与任务
- [ ] 监控：Prometheus 指标 + Grafana 面板（成功率、429 率、代理健康度）
- [ ] Playwright/DrissionPage 路线处理强 JS 渲染与复杂滑块

## License

[MIT](./LICENSE)
