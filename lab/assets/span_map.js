/*
 * 政务门户前端资源：文章详情页里的「发布时间 / 浏览量 / 文号」等数字字段
 * 不直接输出，而是渲染成 <span class="d" data-k="s3"></span> 占位节点，
 * 由本文件中的字典在浏览器端还原。
 *
 * 爬虫侧做法：不要用正则去抠这份 JS，直接把 JS 丢给 JS 引擎执行，拿它导出的字典
 * （见 crawler/js_engine.py -> call_source(response.text, "getSpanMap")）。
 */
var window = typeof window !== "undefined" ? window : globalThis;

(function (w) {
    var _0x4f1a = {
        s0: "6", s1: "9", s2: "2", s3: "7", s4: "0",
        s5: "4", s6: "8", s7: "1", s8: "5", s9: "3"
    };

    function _0x2c9d(k) {
        return Object.prototype.hasOwnProperty.call(_0x4f1a, k) ? _0x4f1a[k] : "";
    }

    w.getSpanMap = function () {
        return _0x4f1a;
    };
    w.decodeSpan = function (keys) {
        var out = "";
        for (var i = 0; i < keys.length; i++) {
            out += _0x2c9d(keys[i]);
        }
        return out;
    };
})(window);
