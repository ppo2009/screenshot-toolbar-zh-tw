"""踩坑 35：編輯視窗的四個問題（2026-11-07 查出）
1. 方框拉角拉過對邊會翻過來，畫圖出錯，「完成」「另存」按不動
2. 在 AI 欄／文字框打字時，Backspace、Delete、Ctrl+Z 會傳到編輯視窗，刪掉標注；AI 欄按 Esc 會整個取消
3. 文字標注的點選範圍固定「字級 × 12」寬，旁邊的方框點不到
4. TextWindow 複製失敗也顯示「已複製」
"""
import importlib.util
import os
import sys
import tkinter as tk
from types import SimpleNamespace

import pytest
from PIL import Image
import 圖片標注  # noqa: E402  拆檔後名字在這個檔（2026-11-14）

HERE = os.path.dirname(__file__)
sys.path.insert(0, os.path.join(HERE, '..', 'lib'))
sys.path.insert(0, os.path.join(HERE, '..'))
spec = importlib.util.spec_from_file_location("截圖_editor_bugs_35", os.path.join(HERE, '..', '工具列.py'))
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)


# --- 1. 方框不會翻過來 ---
@pytest.mark.parametrize("handle,dx,dy", [("se", -150, -20), ("nw", 0, 150), ("sw", 300, -300), ("ne", -300, 300)])
def test_resize_rect_past_opposite_edge_never_flips(handle, dx, dy):
    ed = SimpleNamespace(ops=[{"kind": "rect", "box": (100, 100, 200, 200), "color": "#FF3B30", "width": 6}])
    mod.Editor._resize_op(ed, 0, handle, dx, dy)
    x0, y0, x1, y1 = ed.ops[0]["box"]
    assert x1 - x0 >= 圖片標注.MIN_OP_SIZE and y1 - y0 >= 圖片標注.MIN_OP_SIZE
    圖片標注.render_ops(Image.new("RGB", (400, 300), "white"), ed.ops)  # 修前這裡丟 ValueError


def test_resize_rect_normal_drag_unchanged():
    ed = SimpleNamespace(ops=[{"kind": "mosaic", "box": (100, 100, 200, 200)}])
    mod.Editor._resize_op(ed, 0, "se", 30, 40)
    assert ed.ops[0]["box"] == (100, 100, 230, 240)


# --- 3. 文字點選範圍 ---
def test_text_bbox_fits_short_text():
    op = {"kind": "text", "pos": (100, 100), "text": "這裡", "size": 34, "color": "#FF3B30"}
    x0, y0, x1, y1 = 圖片標注.text_op_bbox(op)
    assert x0 >= 95 and x1 < 100 + 34 * 4  # 兩個字，不是 34×12＝408 寬
    assert y1 > y0


def test_click_on_rect_next_to_short_text_selects_rect():
    ed = SimpleNamespace(s=1.0, ops=[
        {"kind": "rect", "box": (220, 90, 400, 200), "color": "#FF3B30", "width": 6},
        {"kind": "text", "pos": (100, 100), "text": "這裡", "size": 34, "color": "#FF3B30"},
    ])
    assert mod.Editor._hit_test(ed, 250, 92) == 0   # 修前是 1（文字）
    assert mod.Editor._hit_test(ed, 120, 120) == 1  # 點在字上還是選到文字


def test_multiline_text_bbox_covers_all_lines():
    one = 圖片標注.text_op_bbox({"pos": (0, 0), "text": "第一行", "size": 30})
    two = 圖片標注.text_op_bbox({"pos": (0, 0), "text": "第一行\n第二行", "size": 30})
    assert two[3] > one[3] + 20


# --- 4. 複製失敗要照實說 ---
@pytest.mark.parametrize("ok,want", [(True, "✓ 已複製"), (False, "✗ 剪貼簿忙碌，再按一次")])
def test_text_window_copy_reports_clipboard_result(monkeypatch, ok, want):
    monkeypatch.setattr(mod.clipboard_win, "set_text", lambda t: ok)
    shown = {}
    win = SimpleNamespace(box=SimpleNamespace(get=lambda a, b: "內容"),
                          copy_btn=SimpleNamespace(configure=lambda **k: shown.update(k)),
                          after=lambda ms, f: None)
    mod.TextWindow.copy_all(win)
    assert shown["text"] == want


# --- 2. 輸入欄裡的按鍵（真的 Editor） ---
@pytest.fixture
def editor(monkeypatch):
    monkeypatch.setattr(mod.編輯畫面, "log", lambda *a, **k: None)
    monkeypatch.setattr(mod.Editor, "lift", lambda self, *a: None)
    monkeypatch.setattr(mod.Editor, "focus_force", lambda self: None)
    monkeypatch.setattr(mod.Editor, "_bring_to_foreground", lambda self: None)
    monkeypatch.setattr(mod.Editor, "_is_foreground", lambda self: True)
    real_geom, real_attr = tk.Toplevel.geometry, tk.Toplevel.attributes
    monkeypatch.setattr(mod.Editor, "geometry",
                        lambda self, s=None: real_geom(self, "+-30000+-30000") if s and s.startswith("+")
                        else (real_geom(self, s) if s is not None else real_geom(self)))

    def attr(self, *a):
        if a and a[0] == "-topmost":
            real_attr(self, "-alpha", 0)
            real_geom(self, "+-30000+-30000")
        return real_attr(self, *a)
    monkeypatch.setattr(mod.Editor, "attributes", attr)
    monkeypatch.setattr(tk.Text, "focus_force", lambda self: None)
    # 每個測試檔各載一次 工具列.py，共用同一個 user32 函式：argtypes 會留著別的檔案的 MONITORINFO 類別
    monkeypatch.setattr(mod.user32.GetMonitorInfoW, "argtypes",
                        [mod.wintypes.HANDLE, mod.ctypes.POINTER(mod.螢幕視窗.MONITORINFO)])
    root = tk.Tk()
    root.withdraw()
    try:  # 建不起來也要關掉 root：留著的話會變成別的測試的預設 root，圖片找不到
        done = []
        ed = mod.Editor(root, Image.new("RGB", (600, 400), "white"), done.append)
        ed.update()
        ed.done = done
        yield ed
    finally:
        root.destroy()


def _rect():
    return {"kind": "rect", "box": (10, 10, 100, 100), "color": "#FF3B30", "width": 6}


# 按鍵直接用「綁在編輯視窗上的那層」處理函式送，事件來源設成輸入欄：
# 用 event_generate 的話鍵盤事件會改送到作業系統焦點所在，測試連跑時焦點不一定在這個視窗，結果時好時壞
def test_backspace_in_ai_entry_keeps_selected_rect(editor):
    editor.ops = [_rect()]
    editor.set_tool("select")
    editor.selected_idx = 0
    run = editor._key_guard(editor._delete_selected)
    assert run(SimpleNamespace(widget=editor._ai_entry, keysym="BackSpace")) is None  # 交給輸入欄刪字
    assert len(editor.ops) == 1


def test_ctrl_z_in_text_box_keeps_previous_annotation(editor):
    editor.ops = [_rect()]
    editor._undo_stack = [("ops", 0, 1)]
    editor.set_tool("text")
    editor._start_inline_text(50, 50, (60, 60))
    run = editor._key_guard(lambda e: editor.undo())
    run(SimpleNamespace(widget=editor._text_entry, keysym="z"))
    assert len(editor.ops) == 1


def test_ctrl_z_on_canvas_still_undoes(editor):
    """自我檢查：不在輸入欄時 Ctrl+Z 照樣復原"""
    editor.ops = [_rect()]
    editor._undo_stack = [("ops", 0, 1)]
    editor._key_guard(lambda e: editor.undo())(SimpleNamespace(widget=editor.canvas, keysym="z"))
    assert editor.ops == []


def test_escape_in_ai_entry_does_not_discard_edit(editor):
    editor.ops = [_rect()]
    editor._key_guard(editor._on_escape, in_input=True)(SimpleNamespace(widget=editor._ai_entry, keysym="Escape"))
    assert editor.winfo_exists() and editor.done == []


def test_escape_on_canvas_still_cancels(editor):
    editor._key_guard(editor._on_escape, in_input=True)(SimpleNamespace(widget=editor.canvas, keysym="Escape"))
    assert editor.done == [None]


def test_delete_still_works_after_clicking_canvas_from_ai_entry(editor):
    """點圖要把焦點拿回畫布，不然改完 AI 欄後按 Delete 刪不了選中的框（自我檢查：正常用法不能壞）"""
    # 不靠作業系統焦點（測試連跑時前一個視窗會影響）：分別驗「點圖會把焦點交給畫布」和「畫布上的 Delete 會刪」
    editor.ops = [_rect()]
    editor.set_tool("select")
    focused = []
    editor.canvas.focus_set = lambda: focused.append("canvas")
    s = editor.s
    editor.press(SimpleNamespace(x=50 * s, y=50 * s))
    editor.release(SimpleNamespace(x=50 * s, y=50 * s))
    assert focused and editor.selected_idx == 0
    editor._key_guard(editor._delete_selected)(SimpleNamespace(widget=editor.canvas, keysym="Delete"))
    assert editor.ops == []
