"""框選畫面一關掉就放掉大圖（2026-11-16 踩坑 70：self.canvas ↔ canvas.master 互相參照，關掉的框選畫面要等
Python 循環回收才會放，一晚截 18 張，工具列從 75 MB 堆到 455 MB；規格第 2 節第 8 條）。
注意：這裡的測試不能先手動 gc.collect()，會把問題遮掉（第一次量的時候就被遮掉了）。"""
import ctypes
import gc
import os
import sys
import weakref
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..'))
import 選取畫面  # noqa: E402


def test_finish_drops_big_images_before_calling_back():
    seen = {}
    sel = SimpleNamespace(full="整個桌面", bg="調暗背景", crop_img="框內小圖", canvas="畫布", bar="工具排",
                          grab_release=Mock(), destroy=Mock())
    sel.on_done = lambda img: seen.update(img=img, full=sel.full, bg=sel.bg, crop=sel.crop_img, canvas=sel.canvas)
    選取畫面.Selector.finish(sel, "截好的圖")
    sel.destroy.assert_called_once_with()
    assert seen == {"img": "截好的圖", "full": None, "bg": None, "crop": None, "canvas": None}
    assert sel.bar is None


@pytest.mark.integration
def test_closed_selector_is_freed_without_waiting_for_gc(monkeypatch):
    """用真的框選畫面類別：不搶焦點、不搶鍵盤、建好立刻藏起來（還沒 update 過，不會出現在螢幕上）"""
    import tkinter as tk
    import 黑盒子
    ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
    monkeypatch.setattr(選取畫面.Selector, "focus_force", lambda self: None)
    monkeypatch.setattr(選取畫面.Selector, "grab_set", lambda self: None)
    monkeypatch.setattr(選取畫面.Selector, "grab_release", lambda self: None)
    root = tk.Tk()
    root.withdraw()
    gc.collect()
    gc.disable()  # 模擬工具列閒著、循環回收很久才跑一次的情況
    try:
        before = 黑盒子.memory_mb()
        refs = []
        for _ in range(4):
            sel = 選取畫面.Selector(root, lambda img: None)
            sel.withdraw()
            refs.append(weakref.ref(sel))
            sel.finish(None)
            del sel
            root.update()
        alive = sum(1 for r in refs if r() is not None)
        grown = 黑盒子.memory_mb() - before
    finally:
        gc.enable()
        root.destroy()
    assert alive == 0, f"關掉的框選畫面還有 {alive} 個沒放掉"
    assert grown < 15, f"關掉 4 次後記憶體多了 {grown} MB（修之前每次約 16 MB）"
