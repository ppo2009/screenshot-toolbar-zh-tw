"""選取工具相關邏輯測試（不需要顯示器）"""
import sys
import os
import importlib.util
import 圖片標注  # noqa: E402  拆檔後名字在這個檔（2026-11-14）

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'lib'))

spec = importlib.util.spec_from_file_location(
    "截圖", os.path.join(os.path.dirname(__file__), '..', '工具列.py'))
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)

_dist_to_segment = 圖片標注._dist_to_segment
render_ops = 圖片標注.render_ops

from PIL import Image  # noqa: E402  PIL 在 lib，要先加路徑


# --- _dist_to_segment 測試 ---

def test_dist_point_on_segment():
    assert _dist_to_segment(5, 0, 0, 0, 10, 0) == pytest_approx(0.0)


def test_dist_point_perpendicular():
    d = _dist_to_segment(5, 3, 0, 0, 10, 0)
    assert abs(d - 3.0) < 1e-9


def test_dist_point_beyond_end():
    d = _dist_to_segment(15, 0, 0, 0, 10, 0)
    assert abs(d - 5.0) < 1e-9


def test_dist_degenerate_segment():
    d = _dist_to_segment(3, 4, 0, 0, 0, 0)
    assert abs(d - 5.0) < 1e-9


# --- 移位邏輯測試（直接操作 op dict，不需要 tkinter）---

def _shift_rect(op, dx, dy):
    x0, y0, x1, y1 = op["box"]
    op["box"] = (x0 + dx, y0 + dy, x1 + dx, y1 + dy)


def _shift_pen(op, dx, dy):
    op["points"] = [(x + dx, y + dy) for x, y in op["points"]]


def _shift_arrow(op, dx, dy):
    x0, y0, x1, y1 = op["line"]
    op["line"] = (x0 + dx, y0 + dy, x1 + dx, y1 + dy)


def _shift_text(op, dx, dy):
    tx, ty = op["pos"]
    op["pos"] = (tx + dx, ty + dy)


def test_shift_rect():
    op = {"kind": "rect", "box": (10, 20, 50, 60), "color": "#FF0000", "width": 2}
    _shift_rect(op, 5, 10)
    assert op["box"] == (15, 30, 55, 70)


def test_shift_pen():
    op = {"kind": "pen", "points": [(0, 0), (10, 10), (20, 5)], "color": "#FF0000", "width": 3}
    _shift_pen(op, 3, -2)
    assert op["points"] == [(3, -2), (13, 8), (23, 3)]


def test_shift_arrow():
    op = {"kind": "arrow", "line": (0, 0, 100, 50), "color": "#FF0000", "width": 4}
    _shift_arrow(op, -10, 20)
    assert op["line"] == (-10, 20, 90, 70)


def test_shift_text():
    op = {"kind": "text", "pos": (30, 40), "text": "Hi", "color": "#000000", "size": 22}
    _shift_text(op, 5, -5)
    assert op["pos"] == (35, 35)


# --- 刪除邏輯測試：刪除後 render_ops 不再包含該標注 ---

def test_delete_op_from_ops():
    base = Image.new("RGB", (100, 100), (200, 200, 200))
    ops = [
        {"kind": "rect", "box": (10, 10, 40, 40), "color": "#FF0000", "width": 2},
        {"kind": "rect", "box": (60, 60, 90, 90), "color": "#0000FF", "width": 2},
    ]
    ops.pop(0)
    result_after = render_ops(base, ops)
    # 刪掉第一個 rect 之後結果應與只有第二個 rect 相同
    result_only_second = render_ops(base, [{"kind": "rect", "box": (60, 60, 90, 90), "color": "#0000FF", "width": 2}])
    assert list(result_after.get_flattened_data()) == list(result_only_second.get_flattened_data())


# --- 移動後 render 位置正確 ---

def test_shift_changes_render():
    base = Image.new("RGB", (100, 100), (200, 200, 200))
    op = {"kind": "rect", "box": (10, 10, 30, 30), "color": "#FF0000", "width": 3}
    before = render_ops(base, [op])
    _shift_rect(op, 40, 40)
    after = render_ops(base, [op])
    # 移動後像素應不同
    assert list(before.get_flattened_data()) != list(after.get_flattened_data())
    # 原位置的像素應回到底色
    # 新位置 (50,50) 附近應有紅色像素
    after_pixel = after.getpixel((51, 51))
    assert after_pixel[0] > after_pixel[1]  # R > G → 帶紅色


try:
    from pytest import approx as pytest_approx
except ImportError:
    def pytest_approx(v, **kw):
        return v
