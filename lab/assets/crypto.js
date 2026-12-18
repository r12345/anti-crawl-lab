/*
 * 小说站前端：章节正文以密文下发，本文件是站点打包进页面的解密模块。
 * 链路：POST /api/getchptkey 拿 key -> GET /api/getchpcontent 拿 base64 密文
 *      -> chpDecrypt(cipher, key) 还原 UTF-8 明文。
 *
 * 算法：RC4（key 为 UTF-8 字节，密文为 base64）。
 * 爬虫侧做法：直接把站点 JS 拿下来喂给 execjs（crawler/js_engine.py），
 * 不在 Python 里重写算法，站点换密钥/换算法时只换 JS 文件。
 */
var window = typeof window !== "undefined" ? window : globalThis;

(function (w) {
    "use strict";

    function _b64ToBytes(b64) {
        if (typeof atob === "function") {
            var bin = atob(b64);
            var out = new Uint8Array(bin.length);
            for (var i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i);
            return out;
        }
        return new Uint8Array(Buffer.from(b64, "base64"));
    }

    function _utf8Bytes(str) {
        if (typeof TextEncoder !== "undefined") return new TextEncoder().encode(str);
        return new Uint8Array(Buffer.from(str, "utf8"));
    }

    function _utf8Text(bytes) {
        if (typeof TextDecoder !== "undefined") return new TextDecoder("utf-8").decode(bytes);
        return Buffer.from(bytes).toString("utf8");
    }

    /* RC4 对称流密码：加解密同一套逻辑 */
    function _rc4(keyBytes, data) {
        var S = new Array(256), i, j = 0, t;
        for (i = 0; i < 256; i++) S[i] = i;
        for (i = 0; i < 256; i++) {
            j = (j + S[i] + keyBytes[i % keyBytes.length]) & 255;
            t = S[i]; S[i] = S[j]; S[j] = t;
        }
        var out = new Uint8Array(data.length);
        i = 0; j = 0;
        for (var k = 0; k < data.length; k++) {
            i = (i + 1) & 255;
            j = (j + S[i]) & 255;
            t = S[i]; S[i] = S[j]; S[j] = t;
            out[k] = data[k] ^ S[(S[i] + S[j]) & 255];
        }
        return out;
    }

    w.chpDecrypt = function (cipherB64, key) {
        var cipher = _b64ToBytes(cipherB64);
        var plain = _rc4(_utf8Bytes(String(key)), cipher);
        return _utf8Text(plain);
    };
})(window);
