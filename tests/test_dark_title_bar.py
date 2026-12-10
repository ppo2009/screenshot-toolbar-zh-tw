"""深色標題列（2026-12-02，董事長：「優化程式UI」）：董事長的 Windows 是深色模式（AppsUseLightTheme=0），
工具的視窗內容也是深色（#2b2b2b），但 Tk 開的視窗標題列預設是淺灰（實測 243,243,243）。
改成跟系統一樣的深色標題列。規格第 13 節第 10 條。"""
import ast
import ctypes
import os
import sys
import tkinter as tk
from ctypes import wintypes
from types import SimpleNamespace

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..'))
import 螢幕視窗  # noqa: E402

WINDOWS = {"編輯畫面.py": "Editor", "文字辨識.py": "TextWindow", "AI對話.py": "ChatWindow",
           "文字修正.pyw": ("DictEditor", "ResultWindow")}


class FakeDwm:
    def __init__(self, result=0):
        self.result, self.calls = result, []

    def DwmSetWindowAttribute(self, hwnd, attr, value, size):
        self.calls.append((hwnd.value, attr, ctypes.cast(value, ctypes.POINTER(ctypes.c_int)).contents.value, size))
        return self.result


def fake_window(frame="0x1234", inner=0x9999):
    return SimpleNamespace(update_idletasks=lambda: None, wm_frame=lambda: frame, winfo_id=lambda: inner)


def test_no_outer_frame_yet_sets_nothing():
    """還沒顯示過就藏起來的視窗沒有外框，wm_frame 回傳的是內層：設在內層 Windows 也回成功，但沒用（2026-12-02 實測）"""
    dwm = FakeDwm()
    assert 螢幕視窗.dark_title_bar(fake_window(frame="0x1234", inner=0x1234), dwm=dwm) is False
    assert dwm.calls == []


def test_sets_dark_mode_on_the_outer_frame(monkeypatch):
    moved = []
    monkeypatch.setattr(螢幕視窗.user32, "SetWindowPos", lambda *a: moved.append(a) or 1)
    dwm = FakeDwm()
    assert 螢幕視窗.dark_title_bar(fake_window(), dwm=dwm) is True
    assert dwm.calls == [(0x1234, 20, 1, 4)]  # DWMWA_USE_IMMERSIVE_DARK_MODE＝1，設在外框（wm_frame）上
    assert moved and moved[0][0] == 0x1234 and moved[0][-1] & 0x20  # SWP_FRAMECHANGED：已經顯示的視窗馬上重畫外框
    assert not moved[0][-1] & 0x40  # 不能順便把藏著的視窗顯示出來


def test_old_windows_or_errors_change_nothing(monkeypatch):
    monkeypatch.setattr(螢幕視窗.user32, "SetWindowPos", lambda *a: pytest.fail("設定失敗就不用重畫"))
    assert 螢幕視窗.dark_title_bar(fake_window(), dwm=FakeDwm(result=-2147024809)) is False


def test_closed_window_does_not_raise():
    def gone():
        raise tk.TclError("視窗已關")
    assert 螢幕視窗.dark_title_bar(SimpleNamespace(update_idletasks=lambda: None, wm_frame=gone)) is False


@pytest.mark.integration
def test_real_window_gets_dark_title_bar():
    root = tk.Tk()
    root.withdraw()
    try:
        win = tk.Toplevel(root)
        win.withdraw()  # 不顯示在董事長的螢幕上
        assert 螢幕視窗.dark_title_bar(win) is True
        value = ctypes.c_int(0)
        ctypes.windll.dwmapi.DwmGetWindowAttribute(wintypes.HWND(int(win.wm_frame(), 16)), 20, ctypes.byref(value), 4)
        assert value.value == 1
        assert win.state() == "withdrawn"  # 設深色不會把它叫出來
    finally:
        root.destroy()


def _dark(win):
    value = ctypes.c_int(0)
    ctypes.windll.dwmapi.DwmGetWindowAttribute(wintypes.HWND(int(win.wm_frame(), 16)), 20, ctypes.byref(value), 4)
    return value.value


@pytest.mark.integration
def test_soon_never_shows_a_hidden_window_and_applies_when_shown():
    """建好就藏起來的視窗：不能被叫出來；真的顯示時（Map）才設，設在那時才有的外框上"""
    root = tk.Tk()
    root.withdraw()
    try:
        win = tk.Toplevel(root)
        win.geometry("200x100+-30000+-30000")  # 擺在所有螢幕外面，不會出現在董事長的螢幕上
        螢幕視窗.dark_title_bar_soon(win)
        win.withdraw()
        root.update()
        assert win.state() == "withdrawn"
        win.deiconify()
        root.update()
        assert _dark(win) == 1
    finally:
        root.destroy()


@pytest.mark.integration
def test_soon_on_an_already_shown_window():
    """編輯畫面在 __init__ 裡就已經擺好、顯示出來了，之後才呼叫：也要設到"""
    root = tk.Tk()
    root.withdraw()
    try:
        win = tk.Toplevel(root)
        win.geometry("200x100+-30000+-30000")
        root.update()
        assert win.winfo_ismapped()
        螢幕視窗.dark_title_bar_soon(win)
        root.update()
        assert _dark(win) == 1
    finally:
        root.destroy()


@pytest.mark.integration
def test_soon_on_a_window_closed_right_away_is_harmless():
    root = tk.Tk()
    root.withdraw()
    errors = []
    root.report_callback_exception = lambda *a: errors.append(a[1])
    try:
        win = tk.Toplevel(root)
        螢幕視窗.dark_title_bar_soon(win)
        win.destroy()
        root.update()
        assert errors == []
    finally:
        root.destroy()


def _init_calls(path, cls):
    tree = ast.parse(open(os.path.join(HERE, '..', path), encoding="utf-8").read())
    node = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == cls)
    init = next(n for n in node.body if isinstance(n, ast.FunctionDef) and n.name == "__init__")
    return [c for c in ast.walk(init) if isinstance(c, ast.Call) and getattr(c.func, "id", None) == "dark_title_bar_soon"]


@pytest.mark.parametrize("path,cls", [(p, c) for p, cs in WINDOWS.items() for c in ((cs,) if isinstance(cs, str) else cs)])
def test_every_dark_window_uses_it(path, cls):
    calls = _init_calls(path, cls)
    assert calls and isinstance(calls[0].args[0], ast.Name) and calls[0].args[0].id == "self", f"{cls} 沒有設深色標題列"
