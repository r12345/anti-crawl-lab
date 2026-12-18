# 反爬案例复盘（对应靶场里的四个「站点」）

> 靶场是对真实反爬套路的**自建复现**，数据是本地生成的，不涉及真实站点。
> 每个案例按「现象 → 定位 → 爬虫实现 → 怎么验证 → 面试追问」整理。

---

## 案例一：占位 span 数字混淆（政务门户 `/gov/detail/{id}`）

**现象**
详情页源码里发布时间、浏览量、正文里的数字都不是文本，而是一串：

```html
<span class="d" data-k="s2"></span><span class="d" data-k="s4"></span>
```

页面底部引了 `<script src="/assets/span_map.js"></script>`。在 Elements 面板看到的是渲染后的正常数字，所以**必须看 Network 里的原始 HTML**。

**定位**
1. DevTools → Network → 选中详情请求 → Response，确认原始 HTML 中没有数字；
2. 全局 Search `data-k`，定位到 `span_map.js` 里的 `getSpanMap()` 导出映射 `{s0:"6", s1:"9", ...}`；
3. 靶场里 `lab/app.py::_encode_digits` 是加密侧，可直接对照。

**爬虫实现**（`crawler/spiders/gov_news.py` + `crawler/parsers.py`）
1. `start_requests` 先请求 `span_map.js`，用 `execjs.call_source(response.text, "getSpanMap")` 拿到字典（**不是**用正则抠 JS 里的对象字面量——站点改变量名/换混淆就失效）；
2. 用 lxml 找 `class` 含 `d` 的 span，按 `data-k` 查表替换成文本（`restore_spans`）；
3. 再对还原后的 meta 文本抽 `发布时间` / `浏览量` / `来源`。

**怎么验证**
- `tests/test_parsers.py`：占位节点带多余属性、空白、未知 key 报错等边界；
- `tests/test_lab.py::test_gov_detail_hides_digits_behind_spans`：确认原始 HTML 可见文本里没有数字；
- `tests/test_e2e.py`：30 篇正文还原后含数字、无 `data-k`/`span` 残留，发布时间全部符合 `YYYY-MM-DD HH:MM`。

**面试追问**
- *为什么不直接肉眼抄映射表写死在代码里？* 站点会换映射/换 key，映射必须以站点 JS 为准；
- *为什么用 lxml 而不是 `re.sub` 替换 span？* 真实页面里占位节点可能带额外属性、空格、嵌套，正则容易漏；lxml 的 XPath 更稳。

---

## 案例二：章节正文 RC4 加密 + 临时 key（小说站）

**现象**
章节页能打开但没有正文，XHR 里两条请求：

```text
POST /api/getchptkey   {"book_id": 1, "chapter_id": 1}
  → {"key": "93f79515862b54d5", "expires_in": 60.0, "algo": "rc4"}
GET  /api/getchpcontent?book_id=1&chapter_id=1&key=93f79515862b54d5
  → {"cipher": "lOmQ6Hs8awpVtbc/...", "algo": "rc4", "words": 612}
```

不带 key 返回 422，假 key / 过期 key / 拿第一章的 key 解第二章都是 403。

**定位**
1. Network 找到这两条 XHR，确认密文是 base64；
2. 全局搜索 `getchpcontent` 或下 XHR 断点，Call Stack 进到 `crypto.js` 的 `chpDecrypt(cipher, key)`；
3. 看算法特征：256 字节 S 盒初始化 + 逐字节异或 = RC4；key 就是接口拿到的那个临时 key。

**爬虫实现**（`crawler/spiders/novel.py`）
`/novel/books` → 逐章 `POST getchptkey`（带 JSON body、Content-Type）→ `parse_key` 拿到 key 后 `GET getchpcontent` → `parse_content` 里 `js_engine.call_asset(base + "/assets/crypto.js", "chpDecrypt", cipher, key)` 解密 → 清洗入库。
- 落库的 `url` 去掉了 `&key=`，避免把临时凭证写进数据；
- `js_engine` 用 `sha1(js源码)` 做 key 缓存编译后的 context，18 章只会编译一次；
- key 有 60s TTL，解密必须在取到密文后立刻做。

**怎么验证**
- `tests/test_js_engine.py`：Python 侧加密 → JS 侧解密结果与明文一致；错误 key 解不出原文；
- `tests/test_lab.py::test_novel_cipher_requires_valid_key`：422 / 403 / key 串章节 / 正常解密全链路；
- `tests/test_e2e.py`：18 章全部入库，正文 > 200 字、无 `\ufffd`，`(book_id, chapter_id)` 覆盖 18 个。

**面试追问**
- *如果换成 AES-CBC？* 关键看 IV 与 padding（Pkcs7），CryptoJS 的 `CryptoJS.AES.decrypt` 直接调站点 JS 即可，不用自己实现 padding；
- *为什么不在 Python 里重写 RC4？* 能用，但站点换算法/换盐就要跟着改；直接跑站点 JS 只换文件。面试时可以补一句：生产里为了性能也可以把已经逆清楚的算法用 Python 重写，并用站点 JS 的输出做差分校验。

---

## 案例三：webpack 打包的 sign + 时间戳窗口（快讯 `/cls/telegraph`）

**现象**
接口必须带 `ts`（毫秒时间戳）和 `sign`（32 位 md5）：
- 签名错 → `403 bad sign`；`ts` 与服务器时间差超过 60s → `403 ts expired`；缺参数 → 422。

**定位**
1. 在 `sign.js` 里全局搜 `sign`、`md5`，能看到 webpack 运行时 `__webpack_require__` 与三个模块：模块 0 是 md5 实现，模块 1 是签名拼接，模块 2 是入口；
2. 模块 1 的拼接规则：`app=CailianpressWeb&os=web&page=<page>&sv=8.4.6&ts=<ts>&key=cls_lab_demo_key` 后做 md5；
3. 入口把结果挂到 `window.__clsBundle__`，页面调用 `telegraphSign(page, ts)`。

**爬虫实现**（`crawler/spiders/cls_news.py`）
```python
ts = int(time.time() * 1000)
sign = call_asset(f"{base}/assets/sign.js", "telegraphSign", page, ts)
url = f"{base}/cls/telegraph?page={page}&ts={ts}&sign={sign}"
```
不重写 md5 拼接：站点改盐、改字段顺序，只换 bundle。

**怎么验证**
- `tests/test_js_engine.py`：JS 版 md5 与 `hashlib.md5` 在空串、英文、长参数串、中文四种输入下完全一致；
- `tests/test_lab.py::test_cls_sign_and_ts_window`：错签 403、过期 ts 403、正常签名 200 且一页 10 条；
- `tests/test_e2e.py`：5 页共 45 条全部入库。

**面试追问**
- *ts 能不能写死？* 不能，服务端有 60s 窗口；重试请求时要重新算 ts 和 sign（靶场里单页请求很快，延迟重试场景需要重新生成请求）；
- *webpack bundle 怎么还原？* 先找入口（`__webpack_require__` 的调用/模块导出），再顺依赖看模块表；强混淆（控制流平坦化、字符串数组）再用 Babel/AST 还原，或直接跑 bundle 调它导出的函数（本项目采用后者，成本最低）。

---

## 案例四：滑块验证码（压暗洞口 + 轨迹校验 + token 门禁）

**现象**
1. `GET /captcha/slider` → `{token, bg, puzzle, width, height, tile}`（bg / puzzle 是 PNG base64，拼图与背景同高，块画在缺口所在行的 x=0 位置）；
2. `POST /captcha/verify` → 提交 `{token, x, trail:[{x,t},...]}`；
3. 通过后返回 `captcha_token`，`GET /captcha/data` 必须带 `X-Captcha-Token`。

**靶场的校验规则**（`lab/app.py::captcha_verify`）
- 没有 `trail` 或少于 5 个点 → 403；
- `trail` 的 `x`、`t` 必须非递减，末点 `x` 等于提交的 `x`，总时长 150–5000 ms；
- `|x - 真实缺口| ≤ 4`；
- 同一 `token` 错 3 次作废；`captcha_token` 300s 过期。

**求解实现**（`crawler/captcha.py`）
- **找缺口**：洞口是原图 ×0.32 压暗的，所以对每个候选横坐标先拟合亮度系数，再取残差最小的位置（公式见 README 第 3 节）。只依赖 NumPy + Pillow；
- **造轨迹**：`ease-out`（三次方）前快后慢 + ±1.5px 抖动，保证不回退、不超过终点，到点后停顿 40–80ms 再松手；
- **换 token**：verify 拿到 `captcha_token` 后带 header 取数。

**实测**：15 轮随机挑战 15/15 命中，残差 0.25–0.31，轨迹总时长 340–640 ms。

**面试追问**
- *极验/顶象这类商业滑块也能这么过吗？* 不能。它们有轨迹加密、设备指纹、风控评分、动态图；工业做法是 DrissionPage/Playwright 真实浏览器 + 拟人交互 + 打码平台兜底，图像识别只是一环；
- *为什么不用 ddddocr？* 通用 OCR 模型需要样本与推理开销；靶场是标准的模板匹配题，拟合亮度后残差接近 0，更轻更可控。通用滑块用 ddddocr/OpenCV `matchTemplate` 也可以，但同样要考虑洞口不透明、干扰块、阴影等变体。

---

## 这套东西的边界（诚实说明）

- 靶场是**自建复现**，结构与参数可控；真实站点的反爬（实习僧字体反爬、财联社 webpack 混淆、商业验证码风控）细节更多，迁移时需要真实浏览器环境、打码/代理质量评估；
- 本项目实现了：UA/Referer、按出口限速、占位 span、章节 RC4 + key TTL、webpack sign + ts、压暗洞口滑块 + 轨迹校验；
- 未实现（README 扩展清单里列了）：真实字体文件（TTF）反爬、TLS/JA3 指纹、scrapy-redis 多机调度、Prometheus 监控。
