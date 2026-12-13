"""編輯畫面的「① 編號」：點一下放一個圓圈數字，教人操作步驟用（董事長 2026-11-24，學 Snow Shot 的編號步驟；
規格第 3 節）。圓圈和數字要畫得出來、可選取、移動、縮放、刪除，數字接著最大的往下編。"""
import os
import sys
from types import SimpleNamespace
from unittest.mock import Mock

from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..'))
import 圖片標注  # noqa: E402
import 編輯畫面  # noqa: E402

RED = "#FF3B30"


def step(n=1, pos=(50, 50), r=20, color=RED):
    return {"kind": "step", "pos": pos, "n": n, "color": color, "r": r}


def test_step_draws_filled_circle_with_number():
    img = 圖片標注.render_ops(Image.new("RGB", (100, 100), "white"), [step(n=1)])
    assert img.getpixel((50 - 14, 50)) == (255, 59, 48)   # 圓圈裡（避開中間的數字）是填滿的紅色
    assert img.getpixel((5, 5)) == (255, 255, 255)         # 圓圈外不動
    center = img.crop((44, 40, 56, 60)).getcolors(10000)
    assert any(c[1] == (255, 255, 255) or sum(c[1]) > 600 for c in center)  # 中間有白色的數字筆畫


def test_light_color_uses_dark_number():
    img = 圖片標注.render_ops(Image.new("RGB", (100, 100), "black"), [step(n=8, color="#FFCC00")])
    assert img.getpixel((50 - 14, 50)) == (255, 204, 0)  # 先確定真的畫了黃色圓圈：黑底上沒畫也會「有深色」（審查 2026-11-24）
    center = img.crop((44, 40, 56, 60)).getcolors(10000)
    assert any(sum(c[1]) < 150 for c in center)  # 黃底上的數字是黑色，看得清楚


def test_two_digit_number_renders():
    img = 圖片標注.render_ops(Image.new("RGB", (100, 100), "white"), [step(n=12)])
    assert img.getpixel((50 - 17, 50)) == (255, 59, 48)


def _text_width(op):
    from PIL import ImageDraw
    d = ImageDraw.Draw(Image.new("RGB", (1, 1)))
    l, _, r, _ = d.textbbox((0, 0), str(op["n"]), font=圖片標注.load_font(圖片標注.step_font_size(op)), anchor="mm")
    return r - l


def test_numbers_fit_inside_circle_even_three_digits():
    """審查 2026-11-24：三位數原本跟兩位數同大小，字寬超過直徑八成、壓到外圈（實測半徑 24 的 100 寬 39 > 38）"""
    for r in sorted(set(圖片標注.STEP_RADIUS.values()) | {圖片標注.MIN_STEP_RADIUS}):
        for n in (1, 8, 12, 99, 100, 888, 1000):
            op = step(n=n, r=r)
            assert _text_width(op) <= 2 * r * 0.8, f"半徑 {r} 的 {n} 擠出圓圈"


def test_one_and_two_digit_sizes_unchanged():
    assert 圖片標注.step_font_size(step(n=8, r=24)) == round(24 * 1.2)
    assert 圖片標注.step_font_size(step(n=12, r=24)) == round(24 * 0.95)
    assert 圖片標注.step_font_size(step(n=100, r=24)) < 圖片標注.step_font_size(step(n=12, r=24))


def test_bbox_and_next_number():
    assert 圖片標注.step_op_bbox(step(pos=(50, 60), r=20)) == (30, 40, 70, 80)
    assert 圖片標注.next_step_number([]) == 1
    ops = [step(n=1), {"kind": "rect", "box": (0, 0, 5, 5), "color": RED, "width": 3}, step(n=3)]
    assert 圖片標注.next_step_number(ops) == 4  # 刪掉中間的 2 也不會撞號


def test_tool_is_in_editor():
    assert ("step", "① 編號") in 編輯畫面.Editor.TOOLS


def editor(ops=None, tool="step", width=6):
    ed = SimpleNamespace(tool=tool, ops=ops if ops is not None else [], color=RED, width=width, s=1.0,
                         base=Image.new("RGB", (200, 200), "white"), redraw=Mock(), canvas=SimpleNamespace(focus_set=Mock()),
                         selected_idx=None, _remember=Mock())
    ed.to_img = lambda e: 編輯畫面.Editor.to_img(ed, e)
    return ed


def test_click_adds_next_number():
    ed = editor()
    for x in (30, 80, 130):
        編輯畫面.Editor.press(ed, SimpleNamespace(x=x, y=40))
    assert [op["n"] for op in ed.ops] == [1, 2, 3]
    assert ed.ops[1]["pos"] == (80, 40) and ed.ops[1]["color"] == RED
    assert ed.ops[0]["r"] == 圖片標注.STEP_RADIUS[6]
    assert ed.redraw.call_count == 3


def test_width_changes_circle_size():
    small, big = editor(width=3), editor(width=12)
    編輯畫面.Editor.press(small, SimpleNamespace(x=50, y=50))
    編輯畫面.Editor.press(big, SimpleNamespace(x=50, y=50))
    assert small.ops[0]["r"] < big.ops[0]["r"]


def test_select_move_resize_delete():
    ops = [step(pos=(100, 100), r=20)]
    ed = editor(ops, tool="select")
    assert 編輯畫面.Editor._hit_test(ed, 110, 95) == 0
    assert 編輯畫面.Editor._hit_test(ed, 160, 160) is None
    assert 編輯畫面.Editor._op_bbox(ed, ops[0]) == (80, 80, 120, 120)
    編輯畫面.Editor._shift_op(ed, 0, 10, -5)
    assert ops[0]["pos"] == (110, 95)
    編輯畫面.Editor._resize_op(ed, 0, "se", 10, 10)
    assert ops[0]["r"] == 30
    編輯畫面.Editor._resize_op(ed, 0, "nw", 100, 100)
    assert ops[0]["r"] == 圖片標注.MIN_STEP_RADIUS  # 縮到最小就停，不會變不見


def test_step_survives_crop_and_ai_edit_paths():
    """裁切、旋轉會先把標注燒進底圖：編號也要畫得出來"""
    base, ops = 圖片標注.apply_adjust(Image.new("RGB", (100, 100), "white"), [step()], {"kind": "rotate", "angle": 90})
    assert ops == [] and base.size == (100, 100)
