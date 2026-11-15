"""踩坑 52：工具列釘在工作列上，切換程式時 Windows 把工作列拉到最上面蓋住工具列，要等 10 秒才回來（像不見了）"""
import ctypes
import importlib.util
import os
import sys
import tkinter as tk
from ctypes import wintypes

import pytest

HERE = os.path.dirname(__file__)
sys.path.insert(0, os.path.join(HERE, '..', 'lib'))
spec = importlib.util.spec_from_file_location("截圖_taskbar_52", os.path.join(HERE, '..', '工具列.py'))
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)
SRC = open(os.path.join(HERE, '..', '工具列.py'), encoding='utf-8').read()
REAL_COVERS = mod.taskbar_covers


class FakeApi:
    """假的視窗清單：order 由上到下；rects[hwnd] = (左, 上, 右, 下)"""
    def __init__(self, order, rects, tray=99):
        self.order, self.rects, self.tray = order, rects, tray

    def FindWindowW(self, cls, title):
        return self.tray

    def GetWindowRect(self, h, pr):
        if h not in self.rects:
            return 0
        r = ctypes.cast(pr, ctypes.POINTER(wintypes.RECT)).contents
        r.left, r.top, r.right, r.bottom = self.rects[h]
        return 1

    def GetTopWindow(self, _):
        return self.order[0] if self.order else None

    def GetWindow(self, h, _):
        i = self.order.index(h)
        return self.order[i + 1] if i + 1 < len(self.order) else None


BAR, TRAY = 5, 99
ON_TASKBAR = {BAR: (2537, 1384, 2754, 1440), TRAY: (0, 1386, 3440, 1440)}


def test_taskbar_above_and_overlapping_is_covered():
    assert mod.taskbar_covers(BAR, FakeApi([1, TRAY, 2, BAR], ON_TASKBAR)) is True


def test_toolbar_above_taskbar_is_not_covered():
    assert mod.taskbar_covers(BAR, FakeApi([1, BAR, 2, TRAY], ON_TASKBAR)) is False


def test_not_on_taskbar_never_triggers():
    """自我檢查：沒釘在工作列上（預設位置在工作列上方）就算工作列在上面也不動"""
    rects = {BAR: (3183, 1306, 3400, 1362), TRAY: (0, 1386, 3440, 1440)}
    assert mod.taskbar_covers(BAR, FakeApi([TRAY, BAR], rects)) is False


def test_lookup_failures_mean_not_covered():
    assert mod.taskbar_covers(BAR, FakeApi([TRAY, BAR], ON_TASKBAR, tray=None)) is False
    assert mod.taskbar_covers(BAR, FakeApi([TRAY, BAR], {TRAY: ON_TASKBAR[TRAY]})) is False
    assert mod.taskbar_covers(BAR, FakeApi([1, 2, TRAY], ON_TASKBAR)) is True   # 自己不在清單＝前面已碰到工作列
    assert mod.taskbar_covers(BAR, FakeApi([1, 2], ON_TASKBAR)) is False


# ---- 真的 Windows 視窗：別的置頂視窗被叫到最上面（像點了工作列），檢查一輪就拉回來 ----
u = ctypes.WinDLL("user32")
u.GetWindow.argtypes = [wintypes.HWND, wintypes.UINT]
u.GetWindow.restype = wintypes.HWND
u.GetTopWindow.argtypes = [wintypes.HWND]
u.GetTopWindow.restype = wintypes.HWND
u.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
u.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int,
                           ctypes.c_int, ctypes.c_int, wintypes.UINT]


class RealApiWithFakeTray:
    def __init__(self, tray):
        self.tray = tray

    def FindWindowW(self, cls, title):
        return self.tray

    def __getattr__(self, name):
        return getattr(u, name)


def _order(*hwnds):
    h, i, pos = u.GetTopWindow(None), 0, {}
    while h and i < 5000:
        if h in hwnds:
            pos[h] = i
        h = u.GetWindow(h, 2)
        i += 1
    return pos


@pytest.fixture
def pair(monkeypatch):
    root = tk.Tk()
    root.withdraw()

    def mk(x):
        w = tk.Toplevel(root)
        w.overrideredirect(True)
        w.attributes("-alpha", 0.01)
        w.geometry(f"40x20+{x}+5")
        w.attributes("-topmost", True)
        return w
    bar, tray = mk(-30000), mk(-29980)   # 畫面外、彼此重疊
    root.update()
    bar.busy = False
    bar._guard_taskbar = lambda: None   # 測試只跑一輪，下一輪排個空的
    hb, ht = int(bar.wm_frame(), 16), int(tray.wm_frame(), 16)
    monkeypatch.setattr(mod, "taskbar_covers", lambda h, api=None: REAL_COVERS(h, RealApiWithFakeTray(ht)))
    yield bar, hb, ht
    root.destroy()


def _raise(h):
    u.SetWindowPos(h, wintypes.HWND(-1), 0, 0, 0, 0, 0x1 | 0x2 | 0x10)  # HWND_TOPMOST，不搬不縮不搶焦點


@pytest.mark.integration
def test_real_windows_covered_toolbar_comes_back_in_one_check(pair):
    bar, hb, ht = pair
    _raise(ht)
    bar.update()
    pos = _order(hb, ht)
    assert pos[ht] < pos[hb] and mod.taskbar_covers(hb)
    mod.Toolbar._guard_taskbar(bar)   # 修前沒有這個檢查：要等 10 秒
    bar.update()
    pos = _order(hb, ht)
    assert pos[hb] < pos[ht] and not mod.taskbar_covers(hb)


@pytest.mark.integration
def test_not_covered_does_not_touch_topmost(pair, monkeypatch):
    """自我檢查：沒被蓋住就不重設置頂（不跟別的視窗搶）"""
    bar, hb, ht = pair
    _raise(hb)
    bar.update()
    calls = []
    real = bar.attributes
    monkeypatch.setattr(bar, "attributes", lambda *a: calls.append(a) or real(*a))
    mod.Toolbar._guard_taskbar(bar)
    assert calls == []


@pytest.mark.integration
def test_busy_skips(pair, monkeypatch):
    """自我檢查：截圖、錄影進行中不動工具列"""
    bar, hb, ht = pair
    _raise(ht)
    bar.update()
    bar.busy = True
    mod.Toolbar._guard_taskbar(bar)
    bar.update()
    pos = _order(hb, ht)
    assert pos[ht] < pos[hb]


@pytest.mark.integration
def test_guard_keeps_running_after_errors(pair, monkeypatch):
    """自我檢查：查詢出錯也要排下一輪，計時器不能斷"""
    bar, hb, ht = pair
    monkeypatch.setattr(mod, "taskbar_covers", lambda h, api=None: 1 / 0)
    later = []
    monkeypatch.setattr(bar, "after", lambda ms, fn: later.append((ms, fn)))
    mod.Toolbar._guard_taskbar(bar)
    assert later and later[0][0] == mod.TASKBAR_CHECK_MS


def test_guard_is_started_with_toolbar():
    assert "self.after(1500, self._guard_taskbar)" in SRC
