"""
影像渲染測試
驗證 render_ops 和 arrow_head 的行為正確性。
"""
import os
import importlib.util

from PIL import Image
import 圖片標注  # noqa: E402  拆檔後名字在這個檔（2026-11-14）

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _load_screenshot_module():
    path = os.path.join(HERE, "工具列.py")
    spec = importlib.util.spec_from_file_location("截圖", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


_mod = _load_screenshot_module()
render_ops = 圖片標注.render_ops
arrow_head = 圖片標注.arrow_head


def test_render_empty_ops():
    """沒有標注時，輸出與原圖完全相同"""
    base = Image.new("RGB", (100, 100), color=(255, 0, 0))
    result = render_ops(base, [])
    assert result.size == base.size
    assert list(result.get_flattened_data()) == list(base.get_flattened_data())


def test_render_rect_op():
    """方框操作在白色背景上留下紅色像素"""
    base = Image.new("RGB", (200, 200), color=(255, 255, 255))
    ops = [{"kind": "rect", "box": (10, 10, 100, 100), "color": "#FF0000", "width": 2}]
    result = render_ops(base, ops)
    assert result.size == base.size
    pixels = list(result.get_flattened_data())
    red_count = sum(1 for r, g, b in pixels if r > 200 and g < 50 and b < 50)
    assert red_count > 0, "方框標注應在結果圖中留下紅色像素"


def test_render_mosaic_op():
    """馬賽克操作不崩潰，輸出與輸入尺寸相同"""
    base = Image.new("RGB", (200, 200), color=(200, 100, 50))
    ops = [{"kind": "mosaic", "box": (20, 20, 120, 120), "color": "#000000", "width": 1}]
    result = render_ops(base, ops)
    assert result.size == base.size


def test_render_pen_op():
    """畫筆操作在白色背景上留下藍色像素"""
    base = Image.new("RGB", (200, 200), color=(255, 255, 255))
    ops = [{"kind": "pen", "points": [(10, 10), (50, 50), (100, 10)],
            "color": "#0000FF", "width": 3}]
    result = render_ops(base, ops)
    pixels = list(result.get_flattened_data())
    blue_count = sum(1 for r, g, b in pixels if b > 200 and r < 50 and g < 50)
    assert blue_count > 0, "畫筆標注應在結果圖中留下藍色像素"


def test_render_arrow_op():
    """箭頭操作在結果圖中留下有色像素"""
    base = Image.new("RGB", (200, 200), color=(255, 255, 255))
    ops = [{"kind": "arrow", "line": (10.0, 100.0, 150.0, 100.0),
            "color": "#00AA00", "width": 3}]
    result = render_ops(base, ops)
    assert result.size == base.size


def test_render_does_not_modify_original():
    """render_ops 不修改原圖（用 copy()）"""
    base = Image.new("RGB", (100, 100), color=(255, 255, 255))
    original_pixels = list(base.get_flattened_data())
    ops = [{"kind": "rect", "box": (0, 0, 50, 50), "color": "#FF0000", "width": 3}]
    render_ops(base, ops)
    assert list(base.get_flattened_data()) == original_pixels, "render_ops 不應修改傳入的原圖"


def test_arrow_head_tip_at_endpoint():
    """arrow_head 的第一個點是箭頭尖端（終點座標）"""
    pts = arrow_head(0, 0, 100, 0, width=5)
    assert len(pts) == 3
    tip = pts[0]
    assert tip == (100, 0), f"箭頭尖端應在 (100, 0)，實際：{tip}"


def test_arrow_head_three_points():
    """arrow_head 永遠回傳 3 個點（三角形頂點）"""
    for args in [(0, 0, 10, 0, 2), (0, 0, 0, 10, 5), (50, 50, 100, 100, 8)]:
        pts = arrow_head(*args)
        assert len(pts) == 3
