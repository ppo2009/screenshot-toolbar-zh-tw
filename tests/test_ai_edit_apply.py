"""AI 改圖套用到編輯器的邏輯測試（座標換算、修圖、套用順序、整批復原；不需要顯示器）"""
import importlib.util
import os
import sys
from types import SimpleNamespace

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'lib'))

spec = importlib.util.spec_from_file_location(
    "截圖_ai_apply", os.path.join(os.path.dirname(__file__), '..', '工具列.py'))
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)

from PIL import Image  # noqa: E402


def _img(w=100, h=80, color=(100, 100, 100)):
    return Image.new("RGB", (w, h), color)


def test_scale_ai_ops_maps_shrunk_coords_back_to_original():
    """AI 看的是縮小圖，回來的座標、線寬、字級都要放大回原圖"""
    ops = [
        {"kind": "rect", "box": (10, 20, 30, 40), "color": "#FF3B30", "width": 6},
        {"kind": "text", "pos": (5, 5), "text": "hi", "color": "#FF3B30", "size": 34},
        {"kind": "blur", "box": None, "radius": 4.0},
        {"kind": "brightness", "factor": 1.2},
    ]
    out = 圖片標注.scale_ai_ops(ops, 2.0)
    assert out[0]["box"] == (20, 40, 60, 80) and out[0]["width"] == 12
    assert out[1]["pos"] == (10, 10) and out[1]["size"] == 68
    assert out[2]["box"] is None and out[2]["radius"] == 8.0
    assert out[3] == {"kind": "brightness", "factor": 1.2}
    assert ops[0]["box"] == (10, 20, 30, 40), "不能改到原本的清單"


def test_apply_adjust_crop_burns_annotations_and_clears_ops():
    base = _img()
    ops = [{"kind": "rect", "box": (0, 0, 99, 79), "color": "#FF3B30", "width": 4}]
    img, new_ops = 圖片標注.apply_adjust(base, ops, {"kind": "crop", "box": (0, 0, 50, 40)})
    assert img.size == (50, 40)
    assert new_ops == []
    assert img.getpixel((1, 1)) == (255, 59, 48), "裁切前的標注要燒進底圖"


def test_apply_adjust_rotate_and_flip_change_geometry():
    base = _img(100, 80)
    base.putpixel((0, 0), (255, 0, 0))
    img, _ = 圖片標注.apply_adjust(base, [], {"kind": "rotate", "angle": 90})
    assert img.size == (80, 100)
    assert img.getpixel((79, 0)) == (255, 0, 0), "順時針轉 90 度，左上角跑到右上角"
    img, _ = 圖片標注.apply_adjust(base, [], {"kind": "flip", "dir": "h"})
    assert img.getpixel((99, 0)) == (255, 0, 0)


def test_apply_adjust_color_changes_keep_annotations():
    base = _img(color=(100, 100, 100))
    ops = [{"kind": "rect", "box": (1, 1, 10, 10), "color": "#FF3B30", "width": 2}]
    img, new_ops = 圖片標注.apply_adjust(base, ops, {"kind": "brightness", "factor": 2.0})
    assert img.getpixel((50, 50)) == (200, 200, 200)
    assert new_ops == ops and new_ops is not ops
    gray, _ = 圖片標注.apply_adjust(Image.new("RGB", (10, 10), (255, 0, 0)), [],
                               {"kind": "saturation", "factor": 0.0})
    r, g, b = gray.getpixel((5, 5))
    assert r == g == b, "鮮豔度 0 要變黑白"


def test_apply_adjust_blur_region_only():
    base = Image.new("RGB", (100, 80), "white")
    for x in range(0, 100, 2):
        for y in range(80):
            base.putpixel((x, y), (0, 0, 0))
    img, _ = 圖片標注.apply_adjust(base, [], {"kind": "blur", "box": (0, 0, 50, 80), "radius": 4})
    assert img.getpixel((25, 40)) not in ((0, 0, 0), (255, 255, 255)), "框內要糊掉"
    assert img.getpixel((80, 40)) == (0, 0, 0), "框外不能動"


def test_apply_ai_actions_crops_after_annotations_and_rotates_last():
    """座標都以原圖為準：先畫標注、再裁切、最後旋轉"""
    base = _img(100, 80)
    actions = [
        {"kind": "rotate", "angle": 90},
        {"kind": "crop", "box": (0, 0, 60, 40)},
        {"kind": "rect", "box": (0, 0, 59, 39), "color": "#FF3B30", "width": 2},
    ]
    img, ops = 圖片標注.apply_ai_actions(base, [], actions)
    assert img.size == (40, 60), "60×40 裁切後再轉 90 度"
    assert ops == []
    assert img.getpixel((39, 0)) == (255, 59, 48), "標注在裁切前就畫上去"


def test_apply_ai_actions_annotations_only_keeps_base_object():
    base = _img()
    actions = [{"kind": "arrow", "line": (1, 1, 50, 50), "color": "#FF3B30", "width": 4}]
    new_base, ops = 圖片標注.apply_ai_actions(base, [{"kind": "pen"}], actions)
    assert new_base is base
    assert [o["kind"] for o in ops] == ["pen", "arrow"]


import pytest  # noqa: E402
import 圖片標注  # noqa: E402  拆檔後名字在這個檔（2026-11-14）

B_UP, B_DOWN = {"kind": "brightness", "factor": 1.3}, {"kind": "brightness", "factor": 0.75}
GRAY = {"kind": "saturation", "factor": 0.0}


@pytest.mark.parametrize("text, expected", [
    ("調亮一點", [B_UP]),
    ("幫我把圖片調亮", [B_UP]),
    ("太暗了", [B_UP]),
    ("亮很多", [{"kind": "brightness", "factor": 1.6}]),
    ("調暗一點", [B_DOWN]),
    ("太亮了，暗一點", [B_DOWN]),  # 同一件事說兩次，只調一次
    ("暗很多", [{"kind": "brightness", "factor": 0.55}]),
    ("大幅調亮", [{"kind": "brightness", "factor": 1.6}]),
    ("向左旋轉180度", [{"kind": "rotate", "angle": 180}]),  # R 審查：原本被拆成左轉＋剩下的 180 度
    ("轉成黑白", [GRAY]),
    ("灰階", [GRAY]),
    ("向右旋轉", [{"kind": "rotate", "angle": 90}]),
    ("逆時針轉90度", [{"kind": "rotate", "angle": 270}]),
    ("左轉", [{"kind": "rotate", "angle": 270}]),
    ("轉180度", [{"kind": "rotate", "angle": 180}]),
    ("旋轉", [{"kind": "rotate", "angle": 90}]),
    ("調亮然後轉黑白", [B_UP, GRAY]),
])
def test_quick_edit_actions_handles_common_commands_locally(text, expected):
    assert 圖片標注.quick_edit_actions(text) == expected


@pytest.mark.parametrize("text", [
    "在右上角加紅色箭頭",     # 標注要看圖，交給 AI
    "把背景調亮",             # 只調一部分，本機做不到
    "把人臉打馬賽克",
    "裁切成正方形",
    "",
    "好亮喔",      # 嫌太亮（描述狀態），不能被當成「再調亮」——Antigravity PR 審查 2026-10-30
    "很暗",        # 嫌太暗，方向不明，交給 AI
    "超亮",
    "不要太亮",    # 有否定詞，交給 AI
])
def test_quick_edit_actions_leaves_other_instructions_to_ai(text):
    assert 圖片標注.quick_edit_actions(text) is None


def test_quick_edit_returns_fresh_dicts():
    a = 圖片標注.quick_edit_actions("調亮")
    a[0]["factor"] = 99
    assert 圖片標注.quick_edit_actions("調亮") == [B_UP]


def test_ai_edit_uses_local_path_without_calling_api(monkeypatch):
    """常用指令走本機：不呼叫 Claude API、直接套用"""
    monkeypatch.setattr(mod.claude_ai, "edit_image", lambda *a, **k: pytest.fail("不該呼叫 API"))
    monkeypatch.setattr(mod.claude_ai, "load_api_key", lambda *a, **k: pytest.fail("不該讀金鑰"))
    ed = SimpleNamespace(
        _ai_entry=SimpleNamespace(get=lambda: "  轉成黑白 "),
        _ai_send_btn=SimpleNamespace(cget=lambda k: "送出 ↵"),
        _commit_text=lambda: None,
        applied=[])
    ed._apply_actions = lambda actions, who: ed.applied.append((actions, who))
    mod.Editor._ai_edit(ed)
    assert ed.applied == [([GRAY], "本機")]


def _fake_editor(base, ops, stack):
    ed = SimpleNamespace(base=base, ops=ops, _undo_stack=stack, selected_idx=None, refits=0)
    ed.redraw = lambda: None
    ed._refit_canvas = lambda: setattr(ed, "refits", ed.refits + 1)
    ed._keep_in_work = lambda: None
    ed._snapshot = lambda: mod.Editor._snapshot(ed)
    ed._remember = lambda snapshot=None: mod.Editor._remember(ed, snapshot)
    return ed


def _op(name):
    return {"kind": "rect", "box": (1, 1, 20, 20), "color": "#FF3B30", "width": 3, "name": name}


def _names(ed):
    return [op["name"] for op in ed.ops]


def test_undo_removes_whole_ai_annotation_batch():
    """一次套用記一筆，所以整批一起復原；再按一次才撤到更早的"""
    ed = _fake_editor(_img(), [], [])
    ed._remember()
    ed.ops.append(_op("手1"))
    ed._remember()
    ed.ops = ed.ops + [_op("AI1"), _op("AI2"), _op("AI3")]
    mod.Editor.undo(ed)
    assert _names(ed) == ["手1"]
    mod.Editor.undo(ed)
    assert ed.ops == []
    mod.Editor.undo(ed)  # 沒有紀錄了：什麼都不做
    assert ed.ops == []


def test_undo_restores_base_after_ai_crop():
    old_base, new_base = _img(100, 80), _img(50, 40)
    ed = _fake_editor(old_base, [_op("舊標注")], [])
    ed._remember()
    ed.base, ed.ops = new_base, []
    mod.Editor.undo(ed)
    assert ed.base is old_base and _names(ed) == ["舊標注"]
    assert ed.refits == 1, "尺寸變回來要重算畫布"


