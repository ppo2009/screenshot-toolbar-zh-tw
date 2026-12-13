"""工作列不再有「截圖」按鈕，入口改到系統匣（2026-12-08，董事長：「截圖是否能從工作列拿掉，放在這邊」）。
原因（踩坑 76，實測）：無框視窗本來就是小工具視窗（不上工作列），但截圖時調透明度（-alpha 0 再 1），
Tk 會重設視窗樣式把小工具視窗標記洗掉，第一次截圖後工作列就冒出按鈕。明講 -toolwindow 才留得住。
用畫面外、幾乎全透明的真視窗量 Windows 樣式，不會出現在董事長畫面上。規格第 1 節第 12 條。"""
import ctypes
import importlib.util
import os
import queue
import sys
import tkinter as tk
from unittest.mock import Mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.join(HERE, '..'), os.path.join(HERE, '..', 'lib')]
spec = importlib.util.spec_from_file_location("截圖_taskbar", os.path.join(HERE, '..', '工具列.py'))
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)

u32 = ctypes.WinDLL("user32")
u32.GetWindowLongW.restype = ctypes.c_long
WS_EX_TOOLWINDOW = 0x80


def ex_style(root):
    root.update()
    return u32.GetWindowLongW(int(root.wm_frame(), 16), -20) & 0xFFFFFFFF


def offscreen_root(toolwindow):
    root = tk.Tk()
    root.overrideredirect(True)
    if toolwindow:
        root.attributes("-toolwindow", True)
    root.attributes("-topmost", True)
    root.geometry("40x20+-6000+-6000")
    return root


def test_alpha_change_strips_tool_window_unless_explicit():
    """原因的對照組：沒明講時調一次透明度就被洗掉（＝工作列冒按鈕）；明講了就一直在"""
    for toolwindow, expect_after in ((False, False), (True, True)):
        root = offscreen_root(toolwindow)
        try:
            assert ex_style(root) & WS_EX_TOOLWINDOW  # 剛開都是
            root.attributes("-alpha", 0)
            root.attributes("-alpha", 1)
            root.withdraw()
            root.deiconify()
            assert bool(ex_style(root) & WS_EX_TOOLWINDOW) == expect_after
        finally:
            root.destroy()


def test_toolbar_sets_tool_window_before_first_capture():
    src = open(os.path.join(HERE, '..', '工具列.py'), encoding='utf-8').read()
    init = src[src.index("    def __init__(self):\n        super().__init__()"):src.index("    def _build_buttons")]
    assert 'self.attributes("-toolwindow", True)' in init


def fake_toolbar():
    tb = Mock()
    tb.tray_queue = queue.Queue()
    return tb


def test_tray_choices_run_toolbar_actions():
    tb = fake_toolbar()
    for name in ("capture", "ocr", "full", "record", "folder", "exit", "不認得"):
        tb.tray_queue.put(name)
    mod.Toolbar._on_tray(tb)
    tb.capture.assert_any_call()
    tb.capture.assert_any_call(ocr=True)
    tb.capture_full.assert_called_once_with()
    tb.record_button.assert_called_once_with()
    tb.open_folder.assert_called_once_with()
    tb._confirm_exit.assert_called_once_with()
    assert tb.tray_queue.empty()


def test_tray_failure_keeps_toolbar_working(monkeypatch):
    """系統匣圖示開不起來（例如 Windows 拒絕）只記一行，工具列照常"""
    root = tk.Tk()
    root.withdraw()
    try:
        logs = []
        monkeypatch.setattr(mod, "log", logs.append)
        monkeypatch.setattr(mod, "TrayIcon", Mock(side_effect=OSError("拒絕")))
        root._on_tray = Mock()
        mod.Toolbar._start_tray(root)
        assert root.tray is None
        assert any("系統匣圖示沒開起來" in line for line in logs)
    finally:
        root.destroy()


def test_tray_event_reaches_tk_main_thread(monkeypatch):
    """圖示那條執行緒呼叫 forward → 進佇列＋Tk 事件 → 主執行緒的 _on_tray 執行（不在別的執行緒動 Tk）"""
    import threading
    root = tk.Tk()
    root.withdraw()
    try:
        seen = []
        made = {}

        class FakeTray:
            def __init__(self, forward):
                made["forward"] = forward

            def start(self):
                return True

        monkeypatch.setattr(mod, "TrayIcon", FakeTray)

        def capture():
            seen.append(threading.current_thread() is threading.main_thread())
            root.quit()
        root.capture = capture
        for name in ("capture_full", "record_button", "open_folder", "_confirm_exit"):
            setattr(root, name, Mock())
        root._on_tray = lambda event=None: mod.Toolbar._on_tray(root)
        root.event_queue = queue.Queue()
        root._poll_events = lambda: mod.Toolbar._poll_events(root)
        root._poll_events()
        mod.Toolbar._start_tray(root)
        # 跟真的一樣：主執行緒在跑 mainloop 時，圖示的執行緒才送進來
        root.after(50, lambda: threading.Thread(target=made["forward"], args=("capture",)).start())
        root.after(5000, root.quit)  # 沒送到也不會卡住
        root.mainloop()
        assert seen == [True]
    finally:
        root.destroy()


def test_click_before_mainloop_runs_once_right_away(monkeypatch):
    """工具列還沒進 mainloop 就點圖示：等一就緒就做、只做一次，不能拖到下次點擊才一起做（踩坑 77、82）"""
    import threading
    root = tk.Tk()
    root.withdraw()
    try:
        made, calls = {}, []

        class FakeTray:
            def __init__(self, forward):
                made["forward"] = forward

            def start(self):
                return True

        monkeypatch.setattr(mod, "TrayIcon", FakeTray)
        root.capture = lambda: (calls.append("capture"), root.quit())
        root._confirm_exit = lambda: calls.append("exit")
        for name in ("capture_full", "record_button", "open_folder"):
            setattr(root, name, Mock())
        root._on_tray = lambda event=None: mod.Toolbar._on_tray(root)
        root.event_queue = queue.Queue()
        root._poll_events = lambda: mod.Toolbar._poll_events(root)
        root._poll_events()
        mod.Toolbar._start_tray(root)

        def early():
            made["forward"]("exit")
        t = threading.Thread(target=early)
        t.start()
        t.join()
        root.after(400, lambda: calls.append("第二次點擊"))
        root.after(400, lambda: threading.Thread(target=made["forward"], args=("capture",)).start())
        root.after(5000, root.quit)
        root.mainloop()
        assert calls == ["exit", "第二次點擊", "capture"]
    finally:
        root.destroy()


def test_destroy_removes_tray_icon():
    class Bare(mod.Toolbar):
        def __init__(self):
            tk.Tk.__init__(self)
            self.withdraw()
    tb = Bare()
    tray = Mock()
    tb.tray = tray
    tb.destroy()
    tray.stop.assert_called_once_with()


def test_destroy_survives_tray_stop_error(monkeypatch):
    class Bare(mod.Toolbar):
        def __init__(self):
            tk.Tk.__init__(self)
            self.withdraw()
    monkeypatch.setattr(mod, "log", lambda *a: None)
    tb = Bare()
    tb.tray = Mock(stop=Mock(side_effect=RuntimeError("壞了")))
    tb.destroy()  # 不能丟例外，視窗照樣關
    try:
        tb.winfo_exists()
        alive = True
    except tk.TclError:
        alive = False
    assert not alive
