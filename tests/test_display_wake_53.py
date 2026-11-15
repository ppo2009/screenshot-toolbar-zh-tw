"""踩坑 53：鎖定／螢幕關掉再回來，Windows 把工具列搬到副螢幕或縮小，要等 10 秒那輪才修好（3～11 秒像不見了）"""
import ctypes
import importlib.util
import os
import sys
import time
import tkinter as tk
from ctypes import wintypes
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

HERE = os.path.dirname(__file__)
sys.path.insert(0, os.path.join(HERE, '..', 'lib'))
spec = importlib.util.spec_from_file_location("截圖_wake_53", os.path.join(HERE, '..', '工具列.py'))
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)
SRC = open(os.path.join(HERE, '..', '工具列.py'), encoding='utf-8').read()


class Bar:
    """只有 _on_moved／_quick_check 用到的東西；after 先收起來，測試自己決定什麼時候跑"""
    _on_moved = mod.Toolbar._on_moved
    _quick_check = mod.Toolbar._quick_check

    def __init__(self):
        self.busy = False
        self.later = []
        self.checks = 0

    def after(self, ms, fn):
        self.later.append((ms, fn))

    def _check_layout(self):
        self.checks += 1


def _ev(w, x=-503, y=1244, wd=102, ht=25):
    return SimpleNamespace(widget=w, x=x, y=y, width=wd, height=ht)


def test_moved_by_windows_starts_quick_checks():
    b = Bar()
    b._on_moved(_ev(b))
    assert b.later == [(mod.QUICK_CHECK_MS, b._quick_check)] and mod.QUICK_CHECK_MS <= 1000
    b.later.pop()[1]()
    assert b.checks == 1                     # 1 秒內就查（修前要等 10 秒那輪）


def test_child_widget_and_same_geometry_are_ignored():
    """自我檢查：裡面的按鈕變大小、同一個位置重複通知都不算"""
    b = Bar()
    b._on_moved(_ev(object()))
    assert b.later == []
    b._on_moved(_ev(b))
    b.later.clear()
    b._quick_running = False
    b._on_moved(_ev(b))
    assert b.later == []


def test_keeps_checking_through_wake_transition_then_stops(monkeypatch):
    """喚醒那 1～2 秒系統回報的螢幕還不對：要連查，不能只查一次；15 秒內沒再被搬就停"""
    clock = [1000.0]
    monkeypatch.setattr(mod.time, "monotonic", lambda: clock[0])
    b = Bar()
    b._on_moved(_ev(b))
    runs = 0
    while b.later and runs < 100:
        b.later.pop(0)[1]()
        clock[0] += 1
        runs += 1
    assert 3 <= b.checks <= mod.QUICK_CHECK_SECONDS + 1
    assert b.later == [] and b._quick_running is False


def test_one_chain_at_a_time():
    """自我檢查：一直被搬（螢幕一閃一閃）也只有一條計時器，不會越疊越多"""
    b = Bar()
    for i in range(5):
        b._on_moved(_ev(b, x=i))
    assert len(b.later) == 1


def test_busy_skips_but_chain_continues(monkeypatch):
    b = Bar()
    b._on_moved(_ev(b))
    b.busy = True
    b.later.pop()[1]()
    assert b.checks == 0 and len(b.later) == 1


def test_errors_do_not_kill_the_chain():
    b = Bar()
    b._check_layout = Mock(side_effect=RuntimeError("查失敗"))
    b._on_moved(_ev(b))
    b.later.pop()[1]()
    assert len(b.later) == 1


def test_keep_topmost_still_runs_the_same_checks():
    tb = Mock()
    tb.attributes.return_value = 1.0
    tb.busy = False
    mod.Toolbar._keep_topmost(tb)
    tb._check_layout.assert_called_once()
    m = Mock()
    mod.Toolbar._check_layout(m)
    assert [c[0] for c in m.method_calls] == ["_restore_if_minimized", "_ensure_on_primary", "_fix_dpi_scaling",
                                              "_restore_natural_size", "_settle_position"]


def test_toolbar_listens_for_moves():
    assert 'self.bind("<Configure>", self._on_moved, add="+")' in SRC


# ---- 真的視窗：像 Windows 那樣用 SetWindowPos 搬走，1 秒多就查到 ----
u = ctypes.WinDLL("user32")
u.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int,
                           ctypes.c_int, ctypes.c_int, wintypes.UINT]


class RealBar(tk.Toplevel):
    _on_moved = mod.Toolbar._on_moved
    _quick_check = mod.Toolbar._quick_check

    def __init__(self, master):
        super().__init__(master)
        self.busy = False
        self.checks = 0
        tk.Label(self, text="截圖").pack()

    def _check_layout(self):
        self.checks += 1


@pytest.fixture
def real_bar():
    root = tk.Tk()
    root.withdraw()
    w = RealBar(root)
    w.overrideredirect(True)
    w.attributes("-alpha", 0.01)
    w.geometry("+-30000+5")
    root.update()
    w.bind("<Configure>", w._on_moved, add="+")
    w._quick_until = 0          # 開窗本身的通知那條讓它跑完，免得算到下面
    end = time.time() + 1.5
    while time.time() < end:
        root.update()
        time.sleep(0.02)
    assert not w.__dict__.get("_quick_running")
    w.checks = 0
    yield w
    root.destroy()


@pytest.mark.integration
def test_real_window_moved_by_windows_is_checked_within_two_seconds(real_bar):
    deadline = time.time() + 3
    u.SetWindowPos(int(real_bar.wm_frame(), 16), None, -29000, 300, 0, 0, 0x1 | 0x4 | 0x10)  # 只搬位置
    start = time.time()
    while time.time() < deadline and real_bar.checks == 0:
        real_bar.update()
        time.sleep(0.02)
    assert real_bar.checks >= 1 and time.time() - start < 2.0
