"""滑块求解器的单元测试：缺口定位准确 + 拖动轨迹满足服务端校验约束。"""
import base64
import random

from crawler.captcha import build_trail, find_gap
from lab.app import _make_slider


def test_find_gap_matches_ground_truth():
    for _ in range(15):
        data = _make_slider()
        x, score = find_gap(base64.b64decode(data["bg"]), base64.b64decode(data["puzzle"]))
        assert x == data["gap_x"]
        assert score < 2.0  # 正确位置残差接近 0（只剩洞口压暗的取整误差）


def test_build_trail_is_human_like():
    rng = random.Random(42)
    for offset in (37, 120, 205):
        trail = build_trail(offset, rng)
        xs = [p["x"] for p in trail]
        ts = [p["t"] for p in trail]
        assert len(trail) >= 5
        assert xs[-1] == offset
        assert all(0 <= x <= offset for x in xs)
        assert xs == sorted(xs)  # 不回退
        assert ts == sorted(ts) and ts[-1] >= 150  # 时长下限
        assert ts[0] > 0
