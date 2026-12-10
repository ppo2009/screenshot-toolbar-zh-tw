"""踩坑 36：框選工具排跑出螢幕、小框沒有框內、快捷鍵按住會重複（2026-11-07 查出）"""
import importlib.util
import os
import sys

import pytest
import 框選幾何  # noqa: E402  拆檔後名字在這個檔（2026-11-14）

HERE = os.path.dirname(__file__)
sys.path.insert(0, os.path.join(HERE, '..', 'lib'))
spec = importlib.util.spec_from_file_location("截圖_select_bugs_36", os.path.join(HERE, '..', '工具列.py'))
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)

# 副螢幕換算成畫布座標（主 3440×1440 在 (0,0)、副 1920×1080 在 (-1920,213)，畫布原點 (-1920,0)）
SECOND = (0, 213, 1920, 1293)


@pytest.mark.parametrize("bar_h", [40, 58])
def test_bar_stays_on_screen_when_box_bottom_is_below_it(bar_h):
    """從主螢幕下方往左拖到副螢幕：框下緣 1400 比副螢幕下緣 1293 還低，工具排要留在副螢幕裡"""
    x, y = 框選幾何.bar_position((800, 600, 3000, 1400), 1077, bar_h, SECOND)
    assert SECOND[1] <= y and y + bar_h <= SECOND[3]


@pytest.mark.parametrize("h", [12, 20, 25, 29])
def test_short_box_still_has_inside_area(h):
    """一行字高的框：框內中間要算「框內」，才能畫紅框、雙擊完成"""
    box = (100, 100, 400, 100 + h)
    assert 框選幾何.hit_test(box, 250, 100 + h / 2) == "move"
    assert 框選幾何.hit_test(box, 250, 100) == "n" and 框選幾何.hit_test(box, 250, 100 + h) == "s"
    assert 框選幾何.hit_test(box, 250, 100 - 10) == "n"  # 往框外的感應不變


def test_narrow_box_still_has_inside_area():
    box = (100, 100, 120, 400)
    assert 框選幾何.hit_test(box, 110, 250) == "move"
    assert 框選幾何.hit_test(box, 100, 250) == "w" and 框選幾何.hit_test(box, 120, 250) == "e"


def test_big_box_reach_unchanged():
    """大框的感應範圍跟以前一樣（框內外各 14）"""
    box = (100, 100, 500, 500)
    assert 框選幾何.hit_test(box, 300, 100 + 14) == "n"
    assert 框選幾何.hit_test(box, 300, 100 + 15) == "move"


def test_hotkeys_do_not_repeat_when_held():
    calls = []
    mod.register_hotkeys(lambda *a: calls.append(a) or 1)
    assert calls and all(mods & mod.MOD_NOREPEAT and mods & mod.MOD_CONTROL and mods & mod.MOD_SHIFT
                         for _, _, mods, _ in calls)
