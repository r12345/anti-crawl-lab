/*
 * 快讯接口的 sign 参数：站点用 webpack 把「md5 模块 + 签名模块」打成一个 bundle，
 * 页面里只有 __webpack_require__(2) 这一个入口。
 *
 * 签名规则（模块 1）：
 *   raw  = "app=CailianpressWeb&os=web&page=<page>&sv=8.4.6&ts=<ts>&key=cls_lab_demo_key"
 *   sign = md5(raw)   // 32 位小写十六进制
 *
 * 爬虫侧做法：不要抄算法，直接把 bundle 丢给 JS 引擎，调它导出的 telegraphSign(page, ts)
 * （见 crawler/spiders/cls_news.py）。站点改盐/改字段顺序时只换 bundle。
 */
var window = typeof window !== "undefined" ? window : globalThis;

(function (modules) {
    var installed = {};

    function __webpack_require__(id) {
        if (installed[id]) return installed[id].exports;
        var module = (installed[id] = { id: id, loaded: false, exports: {} });
        modules[id].call(module.exports, module, module.exports, __webpack_require__);
        module.loaded = true;
        return module.exports;
    }

    window.__clsBundle__ = __webpack_require__(2);
})({
    /* ---- 模块 0：md5 ---- */
    0: function (module, exports) {
        var K = [
            0xd76aa478, 0xe8c7b756, 0x242070db, 0xc1bdceee, 0xf57c0faf, 0x4787c62a, 0xa8304613, 0xfd469501,
            0x698098d8, 0x8b44f7af, 0xffff5bb1, 0x895cd7be, 0x6b901122, 0xfd987193, 0xa679438e, 0x49b40821,
            0xf61e2562, 0xc040b340, 0x265e5a51, 0xe9b6c7aa, 0xd62f105d, 0x02441453, 0xd8a1e681, 0xe7d3fbc8,
            0x21e1cde6, 0xc33707d6, 0xf4d50d87, 0x455a14ed, 0xa9e3e905, 0xfcefa3f8, 0x676f02d9, 0x8d2a4c8a,
            0xfffa3942, 0x8771f681, 0x6d9d6122, 0xfde5380c, 0xa4beea44, 0x4bdecfa9, 0xf6bb4b60, 0xbebfbc70,
            0x289b7ec6, 0xeaa127fa, 0xd4ef3085, 0x04881d05, 0xd9d4d039, 0xe6db99e5, 0x1fa27cf8, 0xc4ac5665,
            0xf4292244, 0x432aff97, 0xab9423a7, 0xfc93a039, 0x655b59c3, 0x8f0ccc92, 0xffeff47d, 0x85845dd1,
            0x6fa87e4f, 0xfe2ce6e0, 0xa3014314, 0x4e0811a1, 0xf7537e82, 0xbd3af235, 0x2ad7d2bb, 0xeb86d391
        ];
        var S = [
            7, 12, 17, 22, 7, 12, 17, 22, 7, 12, 17, 22, 7, 12, 17, 22,
            5, 9, 14, 20, 5, 9, 14, 20, 5, 9, 14, 20, 5, 9, 14, 20,
            4, 11, 16, 23, 4, 11, 16, 23, 4, 11, 16, 23, 4, 11, 16, 23,
            6, 10, 15, 21, 6, 10, 15, 21, 6, 10, 15, 21, 6, 10, 15, 21
        ];

        function toBytes(str) {
            if (typeof TextEncoder !== "undefined") {
                return Array.prototype.slice.call(new TextEncoder().encode(str));
            }
            return Array.prototype.slice.call(Buffer.from(str, "utf8"));
        }

        function md5(str) {
            var msg = toBytes(str);
            var bitLen = msg.length * 8;
            msg.push(0x80);
            while (msg.length % 64 !== 56) msg.push(0);
            var lo = bitLen >>> 0;
            var hi = Math.floor(bitLen / 4294967296) >>> 0;
            msg.push(lo & 255, (lo >>> 8) & 255, (lo >>> 16) & 255, (lo >>> 24) & 255);
            msg.push(hi & 255, (hi >>> 8) & 255, (hi >>> 16) & 255, (hi >>> 24) & 255);

            var a0 = 0x67452301, b0 = 0xefcdab89, c0 = 0x98badcfe, d0 = 0x10325476;
            for (var off = 0; off < msg.length; off += 64) {
                var M = [];
                for (var i = 0; i < 16; i++) {
                    M[i] = msg[off + i * 4] | (msg[off + i * 4 + 1] << 8) |
                        (msg[off + i * 4 + 2] << 16) | (msg[off + i * 4 + 3] << 24);
                }
                var a = a0, b = b0, c = c0, d = d0;
                for (i = 0; i < 64; i++) {
                    var f, g;
                    if (i < 16) { f = (b & c) | (~b & d); g = i; }
                    else if (i < 32) { f = (d & b) | (~d & c); g = (5 * i + 1) % 16; }
                    else if (i < 48) { f = b ^ c ^ d; g = (3 * i + 5) % 16; }
                    else { f = c ^ (b | ~d); g = (7 * i) % 16; }
                    var tmp = d;
                    d = c;
                    c = b;
                    var x = (a + f + K[i] + M[g]) | 0;
                    b = (b + ((x << S[i]) | (x >>> (32 - S[i])))) | 0;
                    a = tmp;
                }
                a0 = (a0 + a) | 0;
                b0 = (b0 + b) | 0;
                c0 = (c0 + c) | 0;
                d0 = (d0 + d) | 0;
            }
            return [a0, b0, c0, d0].map(function (v) {
                var hex = "";
                for (var i = 0; i < 4; i++) {
                    var byte = (v >>> (i * 8)) & 255;
                    hex += (byte < 16 ? "0" : "") + byte.toString(16);
                }
                return hex;
            }).join("");
        }

        module.exports = md5;
    },

    /* ---- 模块 1：签名 ---- */
    1: function (module, exports, __webpack_require__) {
        var md5 = __webpack_require__(0);
        var APP = "CailianpressWeb";
        var OS = "web";
        var SV = "8.4.6";
        var KEY = "cls_lab_demo_key";

        function raw(page, ts) {
            return "app=" + APP + "&os=" + OS + "&page=" + page + "&sv=" + SV +
                "&ts=" + ts + "&key=" + KEY;
        }

        module.exports = {
            sign: function (page, ts) {
                return md5(raw(page, ts));
            }
        };
    },

    /* ---- 模块 2：入口 ---- */
    2: function (module, exports, __webpack_require__) {
        module.exports = __webpack_require__(1);
    }
});

function telegraphSign(page, ts) {
    return window.__clsBundle__.sign(page, String(ts));
}
