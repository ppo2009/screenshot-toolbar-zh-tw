"""踩坑 41：工具列從副螢幕搬回主螢幕的同一輪，讀到的還是副螢幕的縮放，主螢幕上的字被縮成小號、10 秒後才又放大
（重整紀錄 11/08～11/11 共 7 次「搬回主螢幕」緊接「字體縮放 3.00 跟螢幕 1.33 不符」，10 秒後又「1.33 跟螢幕 3.00」）"""
import importlib.util
import os
import sys
import tkinter as tk
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

HERE = os.path.dirname(__file__)
sys.path.insert(0, os.path.join(HERE, '..', 'lib'))
spec = importlib.util.spec_from_file_location("截圖_dpi_after_move_41", os.path.join(HERE, '..', '工具列.py'))
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)


def test_dpi_is_read_after_pending_move_is_applied(monkeypatch):
    """假的視窗：搬移要等 update_idletasks 才生效；生效前讀是副螢幕 96，生效後是主螢幕 216"""
    state = {"moved": False}
    monkeypatch.setattr(mod, "user32", SimpleNamespace(GetDpiForWindow=lambda h: 216 if state["moved"] else 96))
    calls = []
    monkeypatch.setattr(mod, "rescale_widget_fonts", lambda root, s: calls.append(round(s, 2)))
    monkeypatch.setattr(mod, "log", lambda t: None)
    tb = object.__new__(mod.Toolbar)
    tb.busy = False
    tb.wm_frame = lambda: "0x1234"
    tb.update_idletasks = lambda: state.update(moved=True)
    tb.tk = SimpleNamespace(call=lambda *a: 2.996 if len(a) == 2 else None)
    tb._position_on_primary_monitor = Mock()
    tb._font_scaling = 3.0  # 字本來就是照主螢幕排的
    mod.Toolbar._fix_dpi_scaling(tb)
    assert calls == []  # 修前：讀到 96 → 縮成 1.33


def _two_monitors():
    return mod.user32.GetSystemMetrics(80) >= 2  # SM_CMONITORS


@pytest.mark.integration
@pytest.mark.skipif(not _two_monitors(), reason="要有副螢幕才能實測")
def test_real_window_moved_back_to_primary_gets_primary_scaling(monkeypatch):
    """真的視窗：在副螢幕上照 1.33 排好字，搬回主螢幕（還沒閒置）就檢查，要照主螢幕的縮放重排"""
    left = mod.user32.GetSystemMetrics(76)  # SM_XVIRTUALSCREEN：副螢幕在左邊時是負的
    if left >= 0:
        pytest.skip("副螢幕不在主螢幕左邊")
    root = tk.Tk()
    try:
        root.overrideredirect(True)
        root.attributes("-alpha", 0.01)
        tk.Label(root, text="x").pack()
        root.geometry(f"+{left + 300}+600")
        root.update()
        side_dpi = mod.user32.GetDpiForWindow(int(root.wm_frame(), 16))
        root.geometry("+1000+600")  # 跟 _ensure_on_primary 一樣：只下 geometry，還沒閒置
        monkeypatch.setattr(mod, "log", lambda t: None)
        monkeypatch.setattr(mod, "rescale_widget_fonts", lambda r, s: None)
        root.busy = False
        root._font_scaling = side_dpi / 72
        root._position_on_primary_monitor = lambda: None
        mod.Toolbar._fix_dpi_scaling(root)
        root.update()
        main_dpi = mod.user32.GetDpiForWindow(int(root.wm_frame(), 16))
        if main_dpi == side_dpi:
            pytest.skip("兩個螢幕縮放一樣，測不出差別")
        assert root._font_scaling == pytest.approx(main_dpi / 72)  # 修前：還是副螢幕的縮放
    finally:
        root.destroy()
