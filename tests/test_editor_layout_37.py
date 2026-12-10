"""踩坑 37：編輯視窗放大圖時，底部不能超出螢幕工作區（壓到工作列、AI 輸入欄被擋）"""
import importlib.util
import os
import sys
import tkinter as tk
from types import SimpleNamespace

import pytest
from PIL import Image

HERE = os.path.dirname(__file__)
sys.path.insert(0, os.path.join(HERE, '..', 'lib'))
spec = importlib.util.spec_from_file_location("截圖_editor_layout_37", os.path.join(HERE, '..', '工具列.py'))
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)


def _monitor(left, top, right, bottom, work_bottom):
    r = SimpleNamespace(left=left, top=top, right=right, bottom=bottom)
    w = SimpleNamespace(left=left, top=top, right=right, bottom=work_bottom)
    return SimpleNamespace(rcMonitor=r, rcWork=w)


@pytest.mark.parametrize("monitor,dpi", [
    (_monitor(0, 0, 3440, 1440, 1386), 216),      # 主螢幕 225%
    (_monitor(-1920, 213, 0, 1293, 1269), 96),    # 副螢幕 100%
])
def test_full_screen_capture_editor_fits_work_area(monkeypatch, monitor, dpi):
    monkeypatch.setattr(mod.編輯畫面, "log", lambda *a, **k: None)
    monkeypatch.setattr(mod.編輯畫面, "cursor_monitor_info", lambda: monitor)
    monkeypatch.setattr(mod.編輯畫面, "monitor_dpi_at_cursor", lambda: dpi)
    for name in ("lift", "focus_force", "_bring_to_foreground"):
        monkeypatch.setattr(mod.Editor, name, lambda self, *a: None)
    placed = {}
    real_geom, real_attr = tk.Toplevel.geometry, tk.Toplevel.attributes

    def geom(self, s=None):
        if s and s.startswith("+"):
            placed["xy"] = s
            return real_geom(self, "+-30000+-30000")
        return real_geom(self, s) if s is not None else real_geom(self)

    def attr(self, *a):
        if a and a[0] == "-topmost":
            real_attr(self, "-alpha", 0)
        return real_attr(self, *a)
    monkeypatch.setattr(mod.Editor, "geometry", geom)
    monkeypatch.setattr(mod.Editor, "attributes", attr)
    root = tk.Tk()
    root.withdraw()
    try:
        w = monitor.rcMonitor.right - monitor.rcMonitor.left
        h = monitor.rcMonitor.bottom - monitor.rcMonitor.top
        ed = mod.Editor(root, Image.new("RGB", (w, h), "white"), lambda im: None)
        ed.update_idletasks()
        top_frame, bottom_frame = mod.螢幕視窗.window_frame_heights(dpi)
        y = int(placed["xy"].split("+")[2])
        outer_bottom = y + top_frame + ed.winfo_reqheight() + bottom_frame
        work = monitor.rcWork
        assert y >= work.top and outer_bottom <= work.bottom, (y, outer_bottom, work.bottom)
    finally:
        root.destroy()


def test_fit_scale_uses_measured_chrome_height():
    ed = SimpleNamespace(_work_wh=(3440, 1386), base=Image.new("RGB", (3440, 1440)), _chrome_h=245)
    s = mod.Editor._fit_scale(ed)
    assert 1440 * s + 245 <= 1386


def test_fit_scale_before_layout_keeps_old_estimate():
    ed = SimpleNamespace(_work_wh=(3440, 1386), base=Image.new("RGB", (3440, 1440)))
    assert mod.Editor._fit_scale(ed) == pytest.approx(min(1.0, 3440 * 0.9 / 3440, (1386 * 0.9 - 100) / 1440))


def test_frame_heights_match_measured_title_bar():
    assert mod.螢幕視窗.window_frame_heights(216)[0] == 65  # 2026-11-07 實測 225% 螢幕標題列＋上邊框
