"""文字修正併進截圖工具列（董事長 2026-11-04：太多小工具在桌面跑）"""
import importlib.util
import os
import sys
import tkinter as tk
from unittest.mock import Mock

import pytest

HERE = os.path.join(os.path.dirname(__file__), '..')
sys.path[:0] = [HERE, os.path.join(HERE, 'lib')]


def load(name, file):
    spec = importlib.util.spec_from_file_location(name, os.path.join(HERE, file))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


text = load("文字修正_merged", "文字修正.pyw")
shot = load("截圖_merged", "工具列.py")


@pytest.fixture
def root(monkeypatch):
    """不開真的背景監看、鍵盤攔截和全域快捷鍵"""
    monkeypatch.setattr(text, "ClipboardWatcher", Mock())
    monkeypatch.setattr(text.打字監看, "TypingWatcher", Mock())
    monkeypatch.setattr(text.錯字學習, "TypoLearner", Mock())
    monkeypatch.setattr(text.threading, "Thread", Mock())
    window = tk.Tk()
    window.withdraw()
    yield window
    window.destroy()


def test_panel_builds_inside_a_frame_and_starts_workers(root):
    host = tk.Frame(root)
    panel = text.TextPanel(host)
    root.update_idletasks()
    assert panel.ai_btn.winfo_manager() == ""  # AI 標籤不上工具列（手動按鈕 11/04 已拿掉）
    panel._watcher.start.assert_called_once_with()
    panel._typing.start.assert_called_once_with()


def test_switches_are_in_the_menu(root):
    panel = text.TextPanel(tk.Frame(root))
    menu = tk.Menu(root, tearoff=0)
    panel.add_menu_items(menu)
    assert menu.entrycget(0, "label") == "✍ 文字修正"
    sub = root.nametowidget(menu.entrycget(0, "menu"))
    assert [sub.entrycget(i, "label") for i in range(sub.index("end") + 1)] == [
        "打字時自動改錯字", "複製時自動修正", "📖 詞庫管理", "▶ YouTube 重點（先複製網址）"]


def test_toggle_uses_menu_state(root):
    panel = text.TextPanel(tk.Frame(root))
    panel._watcher.start.reset_mock()
    panel._auto_on.set(False)
    panel._toggle_auto()
    panel._watcher.stop.assert_called_once_with()
    panel._auto_on.set(True)
    panel._toggle_auto()
    panel._watcher.start.assert_called_once_with()


def test_callback_error_goes_to_the_toolbar(root):
    root.report_callback_exception = Mock()
    panel = text.TextPanel(tk.Frame(root))
    panel.report_callback_exception(ValueError, ValueError("壞了"), None)
    root.report_callback_exception.assert_called_once()


def test_broken_text_tools_do_not_break_screenshot(monkeypatch):
    logs = []
    monkeypatch.setattr(shot, "load_text_tools", Mock(side_effect=RuntimeError("壞了")))
    monkeypatch.setattr(shot, "log", logs.append)
    assert shot.Toolbar._build_text_tools(Mock(), ("字型", 11)) is None
    assert "文字工具載入失敗" in logs[0]


def test_text_tools_module_loads_from_toolbar():
    assert hasattr(shot.load_text_tools(), "TextPanel")


def test_old_shortcut_no_longer_opens_a_window():
    src = open(os.path.join(HERE, "文字修正.pyw"), encoding="utf-8").read()
    assert "__main__" not in src and "mainloop" not in src and "tk.Tk)" not in src


def test_window_size_follows_screen_scaling(root):
    root.tk.call("tk", "scaling", 3.0)
    assert text.scaled(root, 700) > 1500


def test_toolbar_has_no_manual_buttons():
    src = open(os.path.join(HERE, "工具列.py"), encoding="utf-8").read()
    assert "panel.grid(" not in src
