# 简历写法与面试速答

> 原则：只写仓库里**真做过、能指到代码**的东西；靶场是自建模拟，面试时要主动说清楚边界，反而加分。

## 1. 简历项目条目（可直接替换）

**多源采集与反爬演练系统｜独立开发｜2026.12｜[github.com/r12345/anti-crawl-lab](https://github.com/r12345/anti-crawl-lab)**

> 一套「自建反爬靶场 + Scrapy 采集链路」：靶场用 FastAPI 复现政务/小说/快讯/滑块四类反爬，采集侧用 Scrapy + 代理池 + execjs 逐项攻克，全部反爬点可复现、有断言、有量化对照。

- **反爬靶场**：自建 4 个目标站点，覆盖 UA/Referer 校验、按出口 IP 限速 8 req/s（429 + Retry-After）、占位 span 数字混淆、章节正文 RC4 加密 + 60s 临时 key、webpack 打包 sign + ts 有效窗口、压暗洞口滑块 + 拖动轨迹校验 + token 门禁；
- **代理池与中间件**：自写 `ProxyPoolMiddleware` 与代理池（API 拉取、随机取用、502/连接异常失败 3 次淘汰、可用不足 3 个自动刷新、成功抵消失败、并发加锁）；429 不交给 Scrapy 默认重试（同 IP 硬撞），而是给该出口打冷却标记、按 `Retry-After` 异步退避并换出口重试（429 不计入失败淘汰，避免高速抓取时把好代理误杀），单请求最多轮换 6 次；对照实验（3 并发、120 请求、约 13 req/s）成功率由直连 **53.3%** 提升到 **100%**，429 从 56 次降为 0；
- **JS 逆向调用**：三份站点 JS（`span_map.js` / `crypto.js` / `sign.js`）直接交给 execjs（Node）执行并做上下文缓存，不在 Python 重写算法，站点换盐/换算法只换 JS 文件；md5 与 RC4 输出均和 Python 侧做了差分校验；
- **滑块识别**：针对「洞口被压暗」的滑块，用亮度归一化最小二乘残差做模板匹配找缺口（15/15 命中，残差 0.29 左右），叠加 ease-out 拟人拖动轨迹通过服务端轨迹校验，再换 token 取数；
- **统一管道**：3 个 Spider + 滑块通道共用 Pipeline（清洗校验 → sha1(item_key) 去重 → JSONL/MongoDB 落库，可选 Redis 全局去重）；支持断点续爬，同一数据文件二次运行新入库 0 条；一轮全量采集 98 条（政务 30 / 小说 18 章 / 快讯 45 / 滑块 5），**41 个 pytest 用例全绿**，GitHub Actions CI 自动跑。

## 2. 与现有简历条目的对齐建议

| 现在简历里写的 | 建议怎么改 |
| --- | --- |
| 项目经历「多源采集与反爬逆向系统」没有仓库链接 | 项目标题后直接挂 `github.com/r12345/anti-crawl-lab`；HR/面试官会点进去看 README |
| 「覆盖政府门户新闻与小说正文两类目标」「青果代理 API」 | 改成以仓库为准的描述：**自建反爬靶场**复现的站点类型；青果代理 API 是真实项目用的，可保留但要能讲清接口签名/返回格式，没把握就改成「代理池 API」 |
| 「实习僧字体反爬、财联社 Webpack 打包的 sign」 | 仓库里实现的是**占位 span 还原**与**webpack sign 靶场复现**；字体反爬（TTF）没有进仓库，面试时如被追问要说明「字体反爬方案是 fontTools 解析 cmap/轮廓对比，这个项目里做的是占位 span 同类的数字混淆」；或者花半天把 `fontTools` 的字体反爬补进扩展清单再写 |
| 「ddddocr + OpenCV、DrissionPage 模拟拖动」 | 仓库滑块是 NumPy/Pillow 模板匹配 + 轨迹生成；如果保留 ddddocr/DrissionPage 的写法，面试前要能讲出它们哪一步做了识别、哪一步做了拖动，最好在 `docs` 里补一段方案对比 |
| 技能栏「熟悉 JS 逆向 / 字体反爬 / 验证码 / 代理池」 | 保留，但每条最好能指到仓库里对应文件（面试官问「你写过代理池吗」→ 直接说 `crawler/proxy_pool.py`，讲淘汰和刷新条件） |

## 3. 一分钟项目介绍（口语版）

「我做了一个反爬演练系统，分两块：一块是我自己用 FastAPI 写的靶场，把常见的反爬手段都做进去——UA/Referer 校验、按出口 IP 限速、数字用占位 span 混淆、小说章节 RC4 加密加 60 秒临时 key、快讯接口 webpack 打包的 sign 加时间戳窗口、还有滑块验证和拖动轨迹校验；另一块是 Scrapy 采集链路，逐项去破。

我最想讲的是代理池和 429 的处理：默认重试是同一个 IP 硬撞，所以我把 429 从重试状态码里拿出来，交给代理池中间件换出口。429 我特意不记成代理失败，只让它冷却一会儿再按 Retry-After 退避，不然高速抓取时好代理会被成批误淘汰；只有 502 这类故障才算失败，3 次淘汰，可用不足 3 个自动刷新。用 120 个请求做对照实验，直连成功率 53%，3 个代理轮换后 100%，429 从 56 次降到 0。

另外 JS 逆向我没有在 Python 里重写算法，是把站点 JS 抓下来交给 execjs 跑它导出的函数，站点换盐只要换 JS 文件。整个项目 41 个 pytest 用例，端到端跑一遍入库 98 条，再跑一遍去重后新增 0 条。」

## 4. 高频追问速答

1. **为什么 429 不交给 RetryMiddleware？**
   默认重试换不了 IP，限速按出口算，重试再多次也还是 429；项目里 `RETRY_HTTP_CODES` 去掉了 429，由 `ProxyPoolMiddleware.process_response` 处理：给被限速出口打冷却标记（`report_rate_limited`，不计入失败淘汰），按 `Retry-After` 异步退避，再用 `request.replace(meta=..., dont_filter=True)` 换一个不在冷却期的代理重新调度。
2. **代理池怎么防止死循环？**
   两个上限：单个代理 `max_failures=3` 次故障淘汰（只看 5xx/连接异常，429 不算）；单个请求 `PROXY_MAX_ROTATE=6` 次轮换后放弃并计数，不会无限重试。
3. **失败 3 次淘汰会不会误杀？**
   成功一次会抵消一次失败（`fails -= 1`），偶发抖动不会立刻淘汰；429 只冷却一段时间并优先避开该出口，不会消耗失败次数；刷新只补充新批次，带 cooldown 防并发重复拉 API。
4. **断点续爬 / 去重怎么做的？**
   `item_key = sha1(f"{source}:{source_id}")`；DedupePipeline 启动时从 JSONL 回读已存在的 key，运行中内存 set 去重；配 Redis 用 `SADD` 返回 0 判断重复；配 Mongo 用 `item_key` 唯一索引 + `replace_one(upsert=True)` 幂等写入。
5. **execjs 每次调用都起一个 Node 进程吗？**
   execjs 每次 `call` 会通过管道起子进程执行，开销在毫秒级到几十毫秒；项目里按 `sha1(js源码)` 缓存编译后的 context，并在 `start` 里一次性取 JS；如果 QPS 高可以换成常驻 Node 服务/子进程池，或把已逆清楚的算法用 Python 重写并用 JS 结果做差分校验。
6. **滑块为什么不用 OpenCV matchTemplate？**
   洞口被压暗后直接做像素差，最小差异点不是真缺口；所以先最小二乘拟合亮度系数再比残差。OpenCV 的 `TM_CCOEFF_NORMED` 对线性亮度变化有一定鲁棒性，本质思路一致，但 NumPy 版本零额外依赖、可读性更好。
7. **Scrapy 2.13+ 的 Spider 入口变了你知道吗？**
   知道。Scrapy 2.20 已经移除 `start_requests`，入口是 `async def start(self)`；项目里两者都留了（`start()` 给新版，`start_requests()` 兼容 2.13 以前）。中间件签名也改成不再接收 `spider` 参数（新版会弹 deprecation warning）。
8. **真实站点比靶场难在哪？**
   靶场结构和参数可控；真实站点混淆更强（控制流平坦化、字符串数组、VMP）、验证码有风控与设备指纹、IP 质量问题、页面改版频繁。工程上还需要真实浏览器环境（DrissionPage/Playwright）、监控告警、失败重试与死信队列，以及合规评估（robots、速率、数据范围）。
9. **MongoDB / Redis 在你项目里怎么用？**
   设置 `MONGO_URI` 后 `StoragePipeline` 双写并按 `item_key` upsert；设置 `REDIS_URL` 后去重走 Redis SET（适合多机共享去重）。`docker-compose.yml` 里已经把 lab / mongo / redis / crawler 四个服务串起来了。
10. **你是怎么定位到加密参数的？**
    以靶场的小说为例：章节页没有正文 → Network 看 XHR 发现 `getchptkey` 和 `getchpcontent` 两条请求 → 对 `getchpcontent` 下断点，Call Stack 找到 `crypto.js` 的 `chpDecrypt` → 识别 RC4（S 盒 + 异或）→ 用 execjs 直接调用。真实站点也是这套流程：Network → Search/断点 → Call Stack → 算法/调用栈还原。

## 5. 诚实边界（别说成做过）

- 仓库里**没有**：TTF 字体文件反爬、TLS/JA3 指纹伪装、scrapy-redis 多机调度、Prometheus 监控、真实第三方站点采集；
- 如果面试官问「你这不是爬真实网站吗」，就直说：「项目里为了可复现和合规，把真实站点遇到的反爬手段在本地靶场复现了一遍，采集链路是完整的 Scrapy 工程，换成真实站点只需要改 Spider 的解析器和基址」。
