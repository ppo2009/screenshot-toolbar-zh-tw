"""系統匣圖示（2026-12-08，董事長：「截圖是否能從工作列拿掉，放在這邊」＋右下角隱藏圖示區）。
真的開執行緒和隱藏視窗收 Windows 訊息，但 Shell_NotifyIcon 換成假的、右鍵選單換成直接回答，
不會在董事長的系統匣冒出圖示、也不跳選單。規格第 1 節第 12 條。"""
import ctypes
import os
import sys
import threading

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.join(HERE, '..'), os.path.join(HERE, '..', 'lib')]
import 系統匣 as tray  # noqa: E402

u32 = ctypes.WinDLL("user32")
u32.PostMessageW.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_size_t, ctypes.c_ssize_t]
u32.SendMessageW.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_size_t, ctypes.c_ssize_t]


class FakeShell:
    def __init__(self, ok=True):
        self.calls, self.ok = [], ok

    def __call__(self, op, ref):
        nid = ref._obj
        self.calls.append((op, nid.hWnd, nid.uCallbackMessage, nid.szTip))
        return self.ok

    def ops(self):
        return [c[0] for c in self.calls]


def make(events, menu_answer=0, ok=True, tmp_path=None):
    shell = FakeShell(ok)
    icon = tray.TrayIcon(events.append, shell_notify=shell, pick_menu=lambda hwnd: menu_answer,
                         icon_path=tray.write_icon_file(str(tmp_path)) if tmp_path else None)
    return icon, shell


def send(icon, msg, lparam=0):
    u32.SendMessageW(icon.hwnd, msg, 0, lparam)  # 同步送：回來時已經處理完


def test_mouse_actions():
    assert tray.mouse_event_name(tray.WM_LBUTTONUP) == "capture"
    assert tray.mouse_event_name(tray.WM_RBUTTONUP) == "menu"
    assert tray.mouse_event_name(tray.WM_CONTEXTMENU) == "menu"
    assert tray.mouse_event_name(0x0200) is None  # 只是滑過去
    assert tray.mouse_event_name(0x0201) is None  # 左鍵按下（放開才算）


def test_menu_ids_map_back_to_names():
    names = [n for n, _ in tray.MENU_ITEMS if n]
    assert names == ["capture", "ocr", "full", "record", "folder", "exit"]
    for i, (name, _) in enumerate(tray.MENU_ITEMS):
        assert tray.menu_name_for_id(tray.MENU_ID_BASE + i) == name
    assert tray.menu_name_for_id(0) is None  # 點旁邊取消
    assert tray.menu_name_for_id(tray.MENU_ID_BASE + 99) is None


def test_struct_size_matches_windows():
    assert ctypes.sizeof(tray.NOTIFYICONDATAW) == (976 if ctypes.sizeof(ctypes.c_void_p) == 8 else 956)


def test_icon_file_has_all_sizes(tmp_path):
    from PIL import Image
    path = tray.write_icon_file(str(tmp_path))
    with open(path, "rb") as f:
        assert f.read(4) == b"\x00\x00\x01\x00"  # 真的是 .ico 檔頭
    with Image.open(path) as im:
        assert {(16, 16), (32, 32), (48, 48)} <= set(im.info["sizes"])


def test_start_adds_icon_and_stop_removes_it(tmp_path):
    events = []
    icon, shell = make(events, tmp_path=tmp_path)
    assert icon.start()
    hwnd = icon.hwnd
    assert shell.calls[0][:3] == (tray.NIM_ADD, hwnd, tray.WM_TRAY)
    assert "截圖" in shell.calls[0][3]
    assert icon.hicon  # 圖示圖檔載得進來
    icon.stop()
    assert not icon.thread.is_alive()
    assert shell.ops() == [tray.NIM_ADD, tray.NIM_DELETE]
    assert icon.hwnd is None


def test_left_click_captures_and_menu_choice_is_forwarded(tmp_path):
    events = []
    ocr_id = tray.MENU_ID_BASE + [n for n, _ in tray.MENU_ITEMS].index("ocr")
    icon, _ = make(events, menu_answer=ocr_id, tmp_path=tmp_path)
    assert icon.start()
    try:
        send(icon, tray.WM_TRAY, 0x0200)  # 滑過：不做事
        send(icon, tray.WM_TRAY, tray.WM_LBUTTONUP)
        send(icon, tray.WM_TRAY, tray.WM_RBUTTONUP)
        assert events == ["capture", "ocr"]
    finally:
        icon.stop()


def test_menu_cancel_does_nothing(tmp_path):
    events = []
    icon, _ = make(events, menu_answer=0, tmp_path=tmp_path)
    assert icon.start()
    try:
        send(icon, tray.WM_TRAY, tray.WM_RBUTTONUP)
        assert events == []
    finally:
        icon.stop()


def test_explorer_restart_adds_icon_again(tmp_path):
    icon, shell = make([], tmp_path=tmp_path)
    assert icon.start()
    try:
        send(icon, icon._taskbar_created)
        assert shell.ops() == [tray.NIM_ADD, tray.NIM_ADD]
    finally:
        icon.stop()


def test_handler_error_does_not_kill_icon(tmp_path):
    """工具列那邊出錯（例如已經關了），圖示的訊息迴圈不能跟著斷"""
    def boom(name):
        raise RuntimeError("工具列已關")
    shell = FakeShell()
    icon = tray.TrayIcon(boom, shell_notify=shell, pick_menu=lambda h: 0, icon_path=tray.write_icon_file(str(tmp_path)))
    assert icon.start()
    try:
        send(icon, tray.WM_TRAY, tray.WM_LBUTTONUP)
        assert icon.thread.is_alive()
    finally:
        icon.stop()
    assert not icon.thread.is_alive()


def test_add_failure_still_starts(tmp_path):
    """開機剛登入時工作列可能還沒好，加不上去也要繼續跑，等 TaskbarCreated 再加"""
    icon, shell = make([], ok=False, tmp_path=tmp_path)
    assert icon.start()
    try:
        assert icon.thread.is_alive()
    finally:
        icon.stop()


def test_bad_icon_file_falls_back(tmp_path):
    bad = tmp_path / "壞.ico"
    bad.write_bytes(b"not an icon")
    shell = FakeShell()
    icon = tray.TrayIcon([].append, shell_notify=shell, pick_menu=lambda h: 0, icon_path=str(bad))
    assert icon.start()
    try:
        assert shell.ops() == [tray.NIM_ADD]  # 圖示是空的也照樣加（Windows 顯示空白），不能整個沒有
    finally:
        icon.stop()


def test_stop_twice_and_stop_before_start_are_safe(tmp_path):
    icon, _ = make([], tmp_path=tmp_path)
    icon.stop()
    assert icon.start()
    icon.stop()
    icon.stop()
    assert threading.active_count() >= 1
