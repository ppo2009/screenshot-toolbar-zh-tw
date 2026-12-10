"""編輯視窗縮到工作列時，工具列按了要把它叫回來，不能像壞掉一樣沒反應（董事長 2026-11-04）"""
import importlib.util
import os
import sys
import tkinter as tk
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'lib'))
spec = importlib.util.spec_from_file_location(
    "截圖_busy_editor", os.path.join(os.path.dirname(__file__), '..', '工具列.py'))
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)

SRC = open(os.path.join(os.path.dirname(__file__), '..', '工具列.py'), encoding="utf-8").read()


def _toolbar(editor=None):
    tb = SimpleNamespace(busy=True, flash=Mock(), _editor=editor, later=[])
    tb.after = lambda ms, fn, *args: tb.later.append(fn)
    return tb


@pytest.mark.parametrize("press", [
    lambda tb: mod.Toolbar.capture(tb),
    lambda tb: mod.Toolbar.capture(tb, ocr=True),
    lambda tb: mod.Toolbar.capture(tb, edit=True),
    lambda tb: mod.Toolbar.capture(tb, rec=True),
    lambda tb: mod.Toolbar.capture_later(tb),
    lambda tb: mod.Toolbar.capture_quick_ai(tb),
    lambda tb: mod.Toolbar.capture_full(tb),
])
def test_every_button_calls_editor_back_while_busy(press):
    tb = SimpleNamespace(busy=True, _show_open_editor=Mock())
    press(tb)
    tb._show_open_editor.assert_called_once_with()
    assert tb.busy is True  # 還在等編輯視窗，不能開第二個框選


def test_brings_editor_back_and_tells_once():
    editor = Mock()
    tb = _toolbar(editor)
    mod.Toolbar._show_open_editor(tb)
    editor.deiconify.assert_called_once_with()
    editor.lift.assert_called_once_with()
    editor._bring_to_foreground.assert_called_once_with()
    tb.flash.assert_called_once_with("✏ 編輯中…")


def test_repeated_press_does_not_stack_flash():
    """flash 會把當下文字當原字，連按兩下會讓按鈕永遠停在提示文字"""
    tb = _toolbar(Mock())
    mod.Toolbar._show_open_editor(tb)
    mod.Toolbar._show_open_editor(tb)
    assert tb.flash.call_count == 1
    assert tb._editor.deiconify.call_count == 2  # 視窗還是每次都叫回來
    tb.later[0]()
    mod.Toolbar._show_open_editor(tb)
    assert tb.flash.call_count == 2


def test_busy_without_editor_stays_quiet():
    """框選中、OCR、AI 處理中也是 busy，這些情況維持原本的不動作"""
    tb = _toolbar(None)
    mod.Toolbar._show_open_editor(tb)
    tb.flash.assert_not_called()


def test_destroyed_editor_is_ignored():
    editor = Mock()
    editor.winfo_exists.return_value = 0
    tb = _toolbar(editor)
    mod.Toolbar._show_open_editor(tb)
    editor.deiconify.assert_not_called()
    tb.flash.assert_not_called()


def test_tcl_error_does_not_escape():
    editor = Mock()
    editor.deiconify.side_effect = tk.TclError("視窗已關")
    tb = _toolbar(editor)
    mod.Toolbar._show_open_editor(tb)
    tb.flash.assert_not_called()


def test_finish_releases_editor_reference():
    tb = SimpleNamespace(busy=True, _editor=Mock())
    mod.Toolbar._finish_capture(tb, None)
    assert tb._editor is None and tb.busy is False


def test_done_keeps_editor_reference():
    assert "self._editor = Editor(self, img, self._finish_capture)" in SRC


@pytest.mark.integration
def test_real_minimized_window_comes_back():
    """用真的 Tk 視窗驗證：最小化的視窗會恢復，工具列可再通知"""
    root = tk.Tk()
    root.withdraw()
    try:
        win = tk.Toplevel(root)
        win.geometry("120x80+-30000+-30000")
        win._bring_to_foreground = Mock()
        win.update()
        win.iconify()
        win.update()
        assert win.state() == "iconic"
        tb = _toolbar(win)
        mod.Toolbar._show_open_editor(tb)
        win.update()
        assert win.state() == "normal"
        win._bring_to_foreground.assert_called_once_with()
        win.destroy()
        root.update()
        tb.flash.reset_mock()
        tb._editor_noticed = False
        mod.Toolbar._show_open_editor(tb)  # 視窗已關：winfo_exists 仍可呼叫的情況
        tb.flash.assert_not_called()
    finally:
        root.destroy()
