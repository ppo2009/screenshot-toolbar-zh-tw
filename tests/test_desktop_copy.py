"""截圖完自動在桌面也放一份（董事長 2026-12-13：「截圖完 自動存一份在桌面 也存在暫存檔」），原本的「圖片\\截圖」照存"""
import importlib.util
import os
import sys
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from PIL import Image

HERE = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..')
sys.path[:0] = [HERE, os.path.join(HERE, 'lib')]
import 螢幕視窗  # noqa: E402

REAL_DESKTOP = 螢幕視窗.desktop_folder  # conftest 會換成假桌面，先留一份真的
spec = importlib.util.spec_from_file_location("截圖_desktop", os.path.join(HERE, "工具列.py"))
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)


@pytest.fixture
def bar(tmp_path, monkeypatch):
    monkeypatch.setattr(mod, "SAVE_DIR", str(tmp_path / "圖片"))
    monkeypatch.setattr(mod, "copy_image_to_clipboard", lambda img, owner: True)
    tb = SimpleNamespace(busy=True, _editor=None, winfo_id=lambda: 1, flash=Mock(), btn="鈕", attributes=Mock())
    tb.save_file, tb.save_desktop = (SimpleNamespace(get=lambda: True) for _ in range(2))
    tb._store_capture = lambda *a, **k: mod.Toolbar._store_capture(tb, *a, **k)
    return tb


def files(folder):
    return sorted(os.listdir(folder)) if os.path.isdir(folder) else []


def shot():
    return Image.new("RGB", (8, 8), "red")


def said(tb):
    return tb.flash.call_args.args[0]


def test_finished_capture_is_in_both_places(bar, tmp_path):
    mod.Toolbar._finish_capture(bar, shot())
    desk = 螢幕視窗.desktop_folder()
    assert len(files(desk)) == 1 and files(desk) == files(tmp_path / "圖片")
    with Image.open(os.path.join(desk, files(desk)[0])) as img:
        assert img.size == (8, 8) and img.getpixel((0, 0)) == (255, 0, 0)
    assert said(bar) == "✓ 已複製並存檔"


def test_full_screen_capture_also_goes_to_desktop(bar, monkeypatch):
    monkeypatch.setattr(mod, "grab_cursor_monitor", shot)
    monkeypatch.setattr(mod.winsound, "MessageBeep", lambda *a: None)
    mod.Toolbar._grab_full(bar)
    assert len(files(螢幕視窗.desktop_folder())) == 1


@pytest.mark.parametrize("pictures,desktop", [(True, False), (False, True), (False, False)])
def test_switches_are_independent(bar, tmp_path, pictures, desktop):
    bar.save_file = SimpleNamespace(get=lambda: pictures)
    bar.save_desktop = SimpleNamespace(get=lambda: desktop)
    mod.Toolbar._finish_capture(bar, shot())
    assert len(files(tmp_path / "圖片")) == pictures and len(files(螢幕視窗.desktop_folder())) == desktop
    assert said(bar) == ("✓ 已複製並存檔" if pictures or desktop else "✓ 已複製")


def test_copy_only_saves_nothing(bar, tmp_path):
    bar._store_capture(shot(), False)
    assert files(tmp_path / "圖片") == files(螢幕視窗.desktop_folder()) == []


def test_one_place_failing_does_not_stop_the_other(bar, tmp_path, monkeypatch):
    def gone():
        raise OSError("找不到桌面")
    monkeypatch.setattr(mod, "log", Mock())
    with monkeypatch.context() as m:
        m.setattr(螢幕視窗, "desktop_folder", gone)
        mod.Toolbar._finish_capture(bar, shot())
    assert len(files(tmp_path / "圖片")) == 1 and "桌面沒存到" in said(bar) and "已複製" in said(bar)
    (tmp_path / "檔案").write_text("")
    monkeypatch.setattr(mod, "SAVE_DIR", str(tmp_path / "檔案"))  # 資料夾的位置被一個檔案佔住
    mod.Toolbar._finish_capture(bar, shot())
    assert len(files(螢幕視窗.desktop_folder())) == 1 and "截圖資料夾沒存到" in said(bar)


def test_both_places_failing_says_so(bar, tmp_path, monkeypatch):
    (tmp_path / "檔案").write_text("")
    monkeypatch.setattr(mod, "SAVE_DIR", str(tmp_path / "檔案"))
    monkeypatch.setattr(mod, "log", Mock())
    monkeypatch.setattr(螢幕視窗, "desktop_folder", lambda: str(tmp_path / "檔案"))
    mod.Toolbar._finish_capture(bar, shot())
    assert said(bar) == "✓ 已複製，存檔失敗" and bar.busy is False


def test_real_desktop_folder_is_found():
    assert os.path.isdir(REAL_DESKTOP())
