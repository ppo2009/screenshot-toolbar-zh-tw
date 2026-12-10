"""工具列被最小化就還原（2026-11-15 晚上：程式活著，視窗卻是最小化、位置 -32000，看起來像不見了）"""
import ctypes
import importlib.util
import os
import sys
import tkinter as tk
from types import SimpleNamespace

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..'))
spec = importlib.util.spec_from_file_location("截圖_minimized_restore", os.path.join(HERE, '..', '工具列.py'))
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)


def _fake(iconic):
    calls = []
    user32 = SimpleNamespace(IsIconic=lambda h: calls.append(("IsIconic", h)) or iconic,
                             ShowWindow=lambda h, cmd: calls.append(("ShowWindow", h, cmd)) or 1)
    return user32, calls


def test_minimized_toolbar_is_restored_without_focus_and_logged(monkeypatch):
    user32, calls = _fake(True)
    logs = []
    monkeypatch.setattr(mod, "user32", user32)
    monkeypatch.setattr(mod, "log", logs.append)
    tb = SimpleNamespace(wm_frame=lambda: "0x1234")
    mod.Toolbar._restore_if_minimized(tb)
    assert ("ShowWindow", 0x1234, mod.SW_SHOWNOACTIVATE) in calls
    assert mod.SW_SHOWNOACTIVATE == 4  # 4＝還原但不搶焦點；不能用 9（SW_RESTORE）或 deiconify，會搶走董事長正在打字的視窗
    assert len(logs) == 1 and "最小化" in logs[0]


def test_normal_toolbar_is_left_alone(monkeypatch):
    user32, calls = _fake(False)
    logs = []
    monkeypatch.setattr(mod, "user32", user32)
    monkeypatch.setattr(mod, "log", logs.append)
    mod.Toolbar._restore_if_minimized(SimpleNamespace(wm_frame=lambda: "0x1234"))
    assert [c[0] for c in calls] == ["IsIconic"] and logs == []


def test_lookup_error_does_not_escape(monkeypatch):
    """查視窗代號或 IsIconic 出錯：記一次就好，不能往外丟（_keep_topmost 的計時器會斷）"""
    seen = []
    monkeypatch.setattr(mod, "log_once", lambda tb, where, ex: seen.append((where, type(ex).__name__)))

    def broken():
        raise RuntimeError("視窗已關")
    mod.Toolbar._restore_if_minimized(SimpleNamespace(wm_frame=broken))
    assert seen == [("檢查工具列有沒有被最小化", "RuntimeError")]


def test_layout_check_restores_first():
    """被最小化時位置是 -32000：要先還原，再檢查位置，否則會被當成「跑到主螢幕外」亂搬"""
    order = []
    tb = SimpleNamespace(**{name: (lambda n=name: order.append(n)) for name in
                            ("_restore_if_minimized", "_ensure_on_primary", "_fix_dpi_scaling",
                             "_restore_natural_size", "_settle_position")})
    mod.Toolbar._check_layout(tb)
    assert order[0] == "_restore_if_minimized" and len(order) == 5


@pytest.mark.integration
def test_real_minimized_window_comes_back_without_stealing_focus():
    user32 = ctypes.windll.user32
    root = tk.Tk()
    try:
        root.overrideredirect(True)
        root.attributes("-topmost", True)
        root.geometry("120x30+50+50")
        root.update()
        hwnd = int(root.wm_frame(), 16)
        user32.ShowWindow(hwnd, 6)  # SW_MINIMIZE
        root.update()
        assert user32.IsIconic(hwnd)
        before = user32.GetForegroundWindow()
        mod.Toolbar._restore_if_minimized(root)
        root.update()
        assert not user32.IsIconic(hwnd) and user32.IsWindowVisible(hwnd)
        assert user32.GetForegroundWindow() == before
    finally:
        root.destroy()
