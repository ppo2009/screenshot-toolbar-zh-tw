"""📌 釘圖：框完按「📌 釘圖」，截圖變成一張浮在最上層的小圖，擺在原本截的位置（董事長 2026-11-24，學 Snow Shot；
規格第 3 節第 6 條）。可拖、滾輪縮放、右鍵選單複製／另存／關閉，雙擊或 Esc 關掉；關掉就放掉圖。"""
import gc
import importlib.util
import os
import sys
import tkinter as tk
import weakref
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..'))
import 釘圖  # noqa: E402
import 選取畫面  # noqa: E402

spec = importlib.util.spec_from_file_location("截圖_pin", os.path.join(HERE, '..', '工具列.py'))
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)
FAR = (-30000, -30000)  # 測試時擺在畫面外，不會閃到董事長的螢幕


def test_wheel_zoom_steps_and_limits():
    assert 釘圖.next_scale(1.0, 120) == 1.1
    assert 釘圖.next_scale(1.0, -120) == pytest.approx(1 / 1.1, abs=0.001)
    assert 釘圖.next_scale(釘圖.MAX_SCALE, 120) == 釘圖.MAX_SCALE
    assert 釘圖.next_scale(釘圖.MIN_SCALE, -120) == 釘圖.MIN_SCALE
    assert 釘圖.scaled_size((300, 200), 0.5) == (150, 100)
    assert 釘圖.scaled_size((3, 3), 0.2) == (1, 1)  # 再小也至少 1 像素


def test_pin_is_on_the_bar():
    kinds = [k for _, k in 選取畫面.SELECT_ACTIONS]
    assert "pin" in kinds and kinds.index("pin") < kinds.index("copy")


def test_pin_action_crops_and_marks_toolbar():
    master = SimpleNamespace()
    sel = SimpleNamespace(full=Image.new("RGB", (1000, 800), "white"), vx=-10, vy=-20, master=master,
                          sel_box=(100, 100, 400, 300), finish=Mock())
    選取畫面.Selector.act(sel, "pin")
    assert master.pin_next is True
    assert sel.finish.call_args.args[0].size == (300, 200)
    assert sel.region == (90, 80, 390, 280)  # 釘圖擺回原本截的位置（虛擬桌面座標）


def toolbar(pin=True):
    return SimpleNamespace(attributes=Mock(), ocr_next=False, ai_next=None, edit_next=False, ai_btn=None, rec_next=False,
                           copy_only_next=False, pin_next=pin, busy=True, _selector=SimpleNamespace(region=(90, 80, 390, 280)),
                           _finish_capture=Mock(), _store_capture=Mock(), winfo_pointerx=lambda: 5, winfo_pointery=lambda: 6)


def test_done_with_pin_opens_pin_window_at_region(monkeypatch):
    made = Mock()
    monkeypatch.setattr(mod, "PinWindow", made)
    tb = toolbar()
    tb._pin_image = lambda img, sel: mod.Toolbar._pin_image(tb, img, sel)
    img = Image.new("RGB", (20, 20))
    mod.Toolbar.done(tb, img)
    assert made.call_args.args[1] is img and made.call_args.args[2] == (90, 80)
    assert tb.busy is False and tb.pin_next is False
    tb._finish_capture.assert_not_called()  # 釘圖不自動複製、不存檔
    made.call_args.kwargs["copy"](img)
    tb._store_capture.assert_called_once_with(img, False)  # 右鍵「複製」只放剪貼簿


def test_cancel_does_not_leave_pin_for_next_time():
    tb = toolbar()
    mod.Toolbar.done(tb, None)
    assert tb.pin_next is False


def test_pin_window_failure_still_copies(monkeypatch):
    monkeypatch.setattr(mod, "PinWindow", Mock(side_effect=tk.TclError("壞了")))
    monkeypatch.setattr(mod, "log", Mock())
    tb = toolbar()
    img = Image.new("RGB", (20, 20))
    mod.Toolbar._pin_image(tb, img, None)
    tb._store_capture.assert_called_once_with(img, False)  # 開不起來也不白截


def save_pin(monkeypatch, tmp_path, path):
    errors, logs = Mock(), []
    monkeypatch.setattr(釘圖.filedialog, "asksaveasfilename", lambda **kw: str(path) if path else "")
    monkeypatch.setattr(釘圖.messagebox, "showerror", errors)
    monkeypatch.setattr(釘圖, "log", logs.append)
    pin = SimpleNamespace(img=Image.new("RGB", (30, 20), "red"), _save_dir=str(tmp_path))
    釘圖.PinWindow.save_as(pin)
    return errors, logs


def test_save_as_writes_file(monkeypatch, tmp_path):
    errors, logs = save_pin(monkeypatch, tmp_path, tmp_path / "好.png")
    assert (tmp_path / "好.png").exists() and not errors.called and not logs


def test_save_as_cancelled_does_nothing(monkeypatch, tmp_path):
    errors, logs = save_pin(monkeypatch, tmp_path, None)
    assert not errors.called and not logs


def test_save_failure_is_shown_not_swallowed(monkeypatch, tmp_path):
    """審查 2026-11-24：另存失敗（資料夾不見、硬碟滿、權限不夠）原本只進錯誤紀錄，畫面上看不出來"""
    errors, logs = save_pin(monkeypatch, tmp_path, tmp_path / "不存在的資料夾" / "a.png")
    assert errors.called and "另存失敗" in errors.call_args.kwargs["message"]
    assert logs and "另存失敗" in logs[0]


def test_unknown_extension_is_shown(monkeypatch, tmp_path):
    errors, _ = save_pin(monkeypatch, tmp_path, tmp_path / "a.xyz")  # Pillow 認不得副檔名會丟 ValueError
    assert errors.called


@pytest.mark.integration
def test_real_pin_window_drag_zoom_menu_and_close():
    root = tk.Tk()
    root.withdraw()
    try:
        copied = []
        pin = 釘圖.PinWindow(root, Image.new("RGB", (300, 200), "red"), FAR, copy=copied.append, focus=False)
        pin.update_idletasks()
        assert (pin.photo.width(), pin.photo.height()) == (300, 200)
        assert pin.attributes("-topmost") == 1
        pin._zoom(SimpleNamespace(delta=120))
        assert (pin.photo.width(), pin.photo.height()) == (330, 220)
        pin._zoom(SimpleNamespace(delta=-120))
        assert (pin.photo.width(), pin.photo.height()) == (300, 200)
        pin._press(SimpleNamespace(x_root=100, y_root=100))
        start = (pin.winfo_x(), pin.winfo_y())
        pin._drag(SimpleNamespace(x_root=150, y_root=130))
        pin.update_idletasks()
        assert (pin.winfo_x() - start[0], pin.winfo_y() - start[1]) == (50, 30)
        labels = [pin.menu.entrycget(i, "label") for i in range(pin.menu.index("end") + 1)
                  if pin.menu.type(i) == "command"]
        assert labels == ["📋 複製", "💾 另存…", "🔍 原始大小", "✕ 關閉"]
        pin.menu.invoke(0)
        assert copied and copied[0].size == (300, 200)  # 複製的是原圖，不是縮放後的
        pin.close()
        assert not pin.winfo_exists() and pin.img is None and pin.photo is None
    finally:
        root.destroy()


@pytest.mark.integration
def test_closed_pin_is_freed_without_gc():
    """跟框選畫面一樣（踩坑 70）：關掉就要放掉圖，不能等循環回收"""
    root = tk.Tk()
    root.withdraw()
    gc.collect()
    gc.disable()
    try:
        refs = []
        for _ in range(3):
            pin = 釘圖.PinWindow(root, Image.new("RGB", (400, 300), "blue"), FAR, focus=False)
            refs.append(weakref.ref(pin))
            pin.close()
            del pin
            root.update()
        alive = sum(1 for r in refs if r() is not None)
    finally:
        gc.enable()
        root.destroy()
    assert alive == 0, f"關掉的釘圖還有 {alive} 個沒放掉"
