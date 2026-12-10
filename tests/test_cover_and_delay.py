"""選單會縮回去（倒數截圖）、工作管理員蓋住遮罩（按 Enter 直接截它）（董事長 2026-10-30）"""
import importlib.util
import os
import sys
from types import SimpleNamespace
from unittest.mock import Mock

from PIL import Image
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'lib'))
spec = importlib.util.spec_from_file_location(
    "截圖_cover_delay", os.path.join(os.path.dirname(__file__), '..', '工具列.py'))
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)

SRC = open(os.path.join(os.path.dirname(__file__), '..', '工具列.py'), encoding="utf-8").read()
TASKMGR = ("工作管理員", 16, (283, 334, 1444, 1072), True, False, 777)


def test_task_manager_on_top_is_picked():
    assert mod.螢幕視窗.pick_covering_windows([TASKMGR], own_pid=1) == [("工作管理員", (283, 334, 1444, 1072))]


def test_ordinary_hidden_tiny_and_own_windows_are_ignored():
    windows = [
        ("記事本", 1, (0, 0, 800, 600), True, False, 5),          # 一般層：遮罩本來就蓋得住
        ("開始", 16, (0, 0, 800, 600), True, True, 5),            # 被系統隱藏（cloaked）
        ("最小化", 16, (0, 0, 800, 600), False, False, 5),        # 看不見
        ("小圖示", 16, (0, 0, 40, 40), True, False, 5),           # 太小
        ("", 16, (0, 0, 800, 600), True, False, 5),               # 沒標題的系統視窗
        ("截圖", 16, (0, 0, 800, 600), True, False, 1),           # 自己
        TASKMGR,
    ]
    assert [t for t, _ in mod.螢幕視窗.pick_covering_windows(windows, own_pid=1)] == ["工作管理員"]


def test_lookup_failure_means_no_cover(monkeypatch):
    lines = []
    monkeypatch.setattr(mod.螢幕視窗, "log", lines.append)  # 螢幕查詢在 螢幕視窗.py（拆檔第 4 批）

    def boom():
        raise OSError("GetWindowBand 不存在")
    monkeypatch.setattr(mod.螢幕視窗, "_list_top_windows", boom)
    assert mod.螢幕視窗.windows_above_overlay() == []
    assert "查最上層視窗失敗" in lines[0]


@pytest.mark.integration
def test_real_window_list_runs_on_this_machine():
    assert isinstance(mod.螢幕視窗.windows_above_overlay(), list)


def _selector(covers, vx=-1920, vy=0, size=(5000, 1600)):
    sel = SimpleNamespace(covers=covers, full=Image.new("RGB", size, "white"), finish=Mock(), vx=vx, vy=vy)
    return sel


def test_enter_crops_the_covering_window_from_frozen_image():
    sel = _selector([("工作管理員", (283, 334, 1444, 1072))])
    mod.Selector.take_cover(sel)
    img = sel.finish.call_args.args[0]
    assert img.size == (1444 - 283, 1072 - 334)
    assert sel.region == (283, 334, 1444, 1072)  # 範圍錄影也能直接錄它


def test_enter_clamps_window_partly_off_screen():
    sel = _selector([("工作管理員", (-2000, -10, -1800, 300))])
    mod.Selector.take_cover(sel)
    assert sel.finish.call_args.args[0].size == (120, 300)
    assert sel.region == (-1920, 0, -1800, 300)


def test_enter_without_cover_does_nothing():
    sel = _selector([])
    mod.Selector.take_cover(sel)
    sel.finish.assert_not_called()


SELECTOR_SRC = open(os.path.join(os.path.dirname(__file__), '..', '選取畫面.py'), encoding="utf-8").read()  # 拆檔第 4 批


def test_selector_wires_enter_and_hint():
    assert 'self.bind("<Return>", lambda e: self.take_cover())' in SELECTOR_SRC
    assert "self.covers = windows_above_overlay()" in SELECTOR_SRC
    assert "按 Enter 直接截它" in SELECTOR_SRC


def _toolbar(busy=False):
    tb = SimpleNamespace(busy=busy, btn=Mock(), ocr_btn=Mock(), capture=Mock(), shown=[], _show_open_editor=Mock())
    tb.after = lambda ms, fn, *args: fn(*args)  # 倒數直接跑完
    tb._count_down = lambda *a: mod.Toolbar._count_down(tb, *a)
    return tb


def test_capture_later_counts_down_then_captures():
    tb = _toolbar()
    mod.Toolbar.capture_later(tb)
    texts = [c.kwargs["text"] for c in tb.btn.configure.call_args_list]
    assert texts == ["⏱ 3…", "⏱ 2…", "⏱ 1…", "✂ 截圖"]
    tb.capture.assert_called_once_with(ocr=False)
    assert tb.busy is False


def test_capture_later_ocr_counts_on_ocr_button():
    tb = _toolbar()
    mod.Toolbar.capture_later(tb, seconds=1, ocr=True)
    assert [c.kwargs["text"] for c in tb.ocr_btn.configure.call_args_list] == ["⏱ 1…", "🔤 截字"]
    tb.capture.assert_called_once_with(ocr=True)


def test_capture_later_ignored_while_busy():
    tb = _toolbar(busy=True)
    mod.Toolbar.capture_later(tb)
    tb.capture.assert_not_called()
    tb.btn.configure.assert_not_called()


def test_capture_later_is_reachable():
    assert 'self.btn.bind("<Button-3>", lambda e: self.capture_later())' in SRC
    assert 'self.ocr_btn.bind("<Button-3>", lambda e: self.capture_later(ocr=True))' in SRC
    assert "command=self.capture_later)" in SRC
