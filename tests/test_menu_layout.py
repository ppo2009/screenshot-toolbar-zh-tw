"""▾ 選單整理（2026-12-02，董事長：「優化程式UI」）：原本 19 項（連分隔線 22 列），截圖、錄影、重開 AI 中間沒有分隔線；
快捷鍵用全形空白塞在名稱後面，對不齊；有的有圖示有的沒有。改成分組、快捷鍵靠右對齊、每個動作都有圖示，
三個「重開」收成一個子選單。用真的 Tk 選單檢查（不顯示）。規格第 1 節第 11 條。"""
import importlib.util
import os
import sys
import tkinter as tk
from unittest.mock import Mock

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.join(HERE, '..'), os.path.join(HERE, '..', 'lib')]
spec = importlib.util.spec_from_file_location("截圖_menu", os.path.join(HERE, '..', '工具列.py'))
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)

MAIN = [("command", "✂ 截圖", "Ctrl+Shift+S"),
        ("command", "✏ 截圖後編輯（畫筆、AI 改圖）", ""),
        ("command", "🔤 截字（框選後直接複製文字）", ""),
        ("command", "⏱ 3 秒後截圖（先打開選單）", "右鍵按 ✂"),
        ("command", "🖥 全螢幕（遊戲用）", "Ctrl+Shift+A"),
        ("separator", "", ""),
        ("command", "⏺ 圈選範圍錄影（再按一次停止）", ""),
        ("command", "🎬 錄整個畫面／停止", "Ctrl+Shift+R"),
        ("separator", "", ""),
        ("command", "🌐 讀網頁並摘要", ""),
        ("cascade", "🔄 重開 Claude／Codex", ""),
        ("separator", "", ""),
        ("checkbutton", "截圖時隱藏此工具列", ""),
        ("checkbutton", "同時存成 PNG 檔", ""),
        ("checkbutton", "同時存一份到桌面", ""),
        ("checkbutton", "錄完自動加中文字幕", ""),
        ("command", "📁 開啟截圖資料夾", ""),
        ("command", "📁 開啟影片資料夾", ""),
        ("separator", "", ""),
        ("checkbutton", "📌 固定位置", ""),
        ("command", "✕ 結束", "")]
RELOAD = [("command", "重開 Claude＋Codex", "Ctrl+Shift+F5"), ("command", "只重開 Claude", ""), ("command", "只重開 Codex", "")]


def entries(menu):
    out = []
    for i in range(menu.index("end") + 1):
        kind = menu.type(i)
        if kind == "separator":
            out.append(("separator", "", ""))
        else:
            out.append((kind, menu.entrycget(i, "label"), menu.entrycget(i, "accelerator")))
    return out


@pytest.fixture
def toolbar():
    root = tk.Tk()
    root.withdraw()
    for name in ("capture", "capture_later", "capture_full", "record_button", "toggle_record", "reload_ai", "open_folder",
                 "read_webpage", "_toggle_pin", "_confirm_exit"):
        setattr(root, name, Mock(name=name))
    for name in ("hide_on_capture", "save_file", "save_desktop", "auto_subtitle", "_pin_var"):
        setattr(root, name, tk.BooleanVar(root))
    root.text_tools = None
    mod.Toolbar._build_menu(root)
    yield root
    root.destroy()


def test_menu_is_grouped_with_shortcuts_on_the_right(toolbar):
    assert entries(toolbar.menu) == MAIN
    assert not any("Ctrl+" in label for _, label, _ in entries(toolbar.menu))  # 快捷鍵不再塞在名稱裡


def test_every_action_has_an_icon(toolbar):
    for kind, label, _ in entries(toolbar.menu):
        if kind in ("command", "cascade"):
            assert not label[0].isascii() and not "一" <= label[0] <= "鿿", f"「{label}」前面沒有圖示"


def test_menus_are_dark(toolbar):
    """2026-12-08「更新 UI」：▾ 選單跟深色工具列同色；子選單（重開、文字修正）也要一起深色"""
    i = [label for _, label, _ in entries(toolbar.menu)].index("🔄 重開 Claude／Codex")
    sub = toolbar.nametowidget(toolbar.menu.entrycget(i, "menu"))
    later = tk.Menu(toolbar.menu)  # 之後別的程式（文字修正）加的子選單
    for m in (toolbar.menu, sub, later):
        assert str(m.cget("background")) == mod.MENU_COLORS["background"]
        assert str(m.cget("foreground")) == mod.MENU_COLORS["foreground"]
        assert str(m.cget("activebackground")) == mod.MENU_COLORS["activeBackground"]


def test_reload_items_are_in_one_submenu(toolbar):
    i = [label for _, label, _ in entries(toolbar.menu)].index("🔄 重開 Claude／Codex")
    sub = toolbar.nametowidget(toolbar.menu.entrycget(i, "menu"))
    assert entries(sub) == RELOAD
    sub.invoke(0)
    sub.invoke(1)
    sub.invoke(2)
    assert [c.args for c in toolbar.reload_ai.call_args_list] == [(), (("Claude",),), (("Codex",),)]


@pytest.mark.parametrize("label,method,args", [
    ("✂ 截圖", "capture", ()), ("⏱ 3 秒後截圖（先打開選單）", "capture_later", ()),
    ("🖥 全螢幕（遊戲用）", "capture_full", ()), ("⏺ 圈選範圍錄影（再按一次停止）", "record_button", ()),
    ("🎬 錄整個畫面／停止", "toggle_record", ()), ("🌐 讀網頁並摘要", "read_webpage", ()),
    ("📁 開啟截圖資料夾", "open_folder", ()), ("✕ 結束", "_confirm_exit", ())])
def test_items_still_do_the_same_thing(toolbar, label, method, args):
    labels = [lb for _, lb, _ in entries(toolbar.menu)]
    toolbar.menu.invoke(labels.index(label))
    getattr(toolbar, method).assert_called_once_with(*args)


def test_edit_and_ocr_items_capture_with_flags(toolbar):
    labels = [lb for _, lb, _ in entries(toolbar.menu)]
    toolbar.menu.invoke(labels.index("✏ 截圖後編輯（畫筆、AI 改圖）"))
    toolbar.menu.invoke(labels.index("🔤 截字（框選後直接複製文字）"))
    assert [c.kwargs for c in toolbar.capture.call_args_list] == [{"edit": True}, {"ocr": True}]


def test_text_tools_submenu_goes_in_the_tools_group():
    root = tk.Tk()
    root.withdraw()
    try:
        for name in ("capture", "capture_later", "capture_full", "record_button", "toggle_record", "reload_ai",
                     "open_folder", "read_webpage", "_toggle_pin", "_confirm_exit"):
            setattr(root, name, Mock())
        for name in ("hide_on_capture", "save_file", "save_desktop", "auto_subtitle", "_pin_var"):
            setattr(root, name, tk.BooleanVar(root))
        root.text_tools = Mock(add_menu_items=lambda menu: menu.add_cascade(label="✍ 文字修正", menu=tk.Menu(menu)))
        mod.Toolbar._build_menu(root)
        labels = [lb for _, lb, _ in entries(root.menu)]
        assert labels[labels.index("🌐 讀網頁並摘要") + 1] == "✍ 文字修正"
        assert labels[labels.index("✍ 文字修正") + 1] == "🔄 重開 Claude／Codex"
    finally:
        root.destroy()
