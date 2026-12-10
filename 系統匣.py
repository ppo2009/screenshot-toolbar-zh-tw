"""右下角系統匣（隱藏圖示區）的截圖圖示（董事長 2026-12-08：「截圖是否能從工作列拿掉，放在這邊」）。

左鍵點一下＝截圖；右鍵＝小選單（截圖、截字、全螢幕、範圍錄影、截圖資料夾、結束）。
圖示有自己的執行緒和隱藏視窗收 Windows 訊息，選到什麼只把名稱交給 on_event（在這條執行緒上呼叫），
工具列那邊再轉回 Tk 主執行緒處理；Tk 不能從別的執行緒直接動。
檔案總管重開（工作列重建）時會收到 TaskbarCreated，圖示自己再加回去。
"""
import ctypes
import os
import tempfile
import threading
from ctypes import wintypes

from 工具紀錄 import log

user32 = ctypes.WinDLL("user32", use_last_error=True)  # 自己一份，argtypes 不影響主程式那份
shell32 = ctypes.WinDLL("shell32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

LRESULT = ctypes.c_ssize_t
WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)

WM_NULL, WM_DESTROY, WM_CLOSE, WM_COMMAND = 0x0000, 0x0002, 0x0010, 0x0111
WM_LBUTTONUP, WM_RBUTTONUP, WM_CONTEXTMENU = 0x0202, 0x0205, 0x007B
WM_TRAY = 0x8000 + 1  # WM_APP+1：圖示被點時 Windows 送來的訊息
NIM_ADD, NIM_MODIFY, NIM_DELETE = 0, 1, 2
NIF_MESSAGE, NIF_ICON, NIF_TIP = 0x1, 0x2, 0x4
MF_STRING, MF_SEPARATOR = 0x0, 0x800
TPM_RIGHTBUTTON, TPM_RETURNCMD, TPM_NONOTIFY = 0x2, 0x100, 0x80
IMAGE_ICON, LR_LOADFROMFILE = 1, 0x10
SM_CXSMICON, SM_CYSMICON = 49, 50

# 右鍵選單：(名稱, 文字)；名稱交給 on_event，None 是分隔線
MENU_ITEMS = [
    ("capture", "✂  截圖\tCtrl+Shift+S"),
    ("ocr", "🔤  截字（框選後直接複製文字）"),
    ("full", "🖥  全螢幕\tCtrl+Shift+A"),
    ("record", "⏺  圈選範圍錄影（再按一次停止）"),
    (None, None),
    ("folder", "📁  開啟截圖資料夾"),
    (None, None),
    ("exit", "✕  結束截圖工具"),
]
MENU_ID_BASE = 1000


class GUID(ctypes.Structure):
    _fields_ = [("Data1", wintypes.DWORD), ("Data2", wintypes.WORD), ("Data3", wintypes.WORD),
                ("Data4", ctypes.c_ubyte * 8)]


class NOTIFYICONDATAW(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD), ("hWnd", wintypes.HWND), ("uID", wintypes.UINT),
                ("uFlags", wintypes.UINT), ("uCallbackMessage", wintypes.UINT), ("hIcon", wintypes.HICON),
                ("szTip", wintypes.WCHAR * 128), ("dwState", wintypes.DWORD), ("dwStateMask", wintypes.DWORD),
                ("szInfo", wintypes.WCHAR * 256), ("uVersion", wintypes.UINT), ("szInfoTitle", wintypes.WCHAR * 64),
                ("dwInfoFlags", wintypes.DWORD), ("guidItem", GUID), ("hBalloonIcon", wintypes.HICON)]


class WNDCLASSW(ctypes.Structure):
    _fields_ = [("style", wintypes.UINT), ("lpfnWndProc", WNDPROC), ("cbClsExtra", ctypes.c_int),
                ("cbWndExtra", ctypes.c_int), ("hInstance", wintypes.HINSTANCE), ("hIcon", wintypes.HICON),
                ("hCursor", wintypes.HANDLE), ("hbrBackground", wintypes.HBRUSH), ("lpszMenuName", wintypes.LPCWSTR),
                ("lpszClassName", wintypes.LPCWSTR)]


user32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
user32.DefWindowProcW.restype = LRESULT
user32.RegisterClassW.argtypes = [ctypes.POINTER(WNDCLASSW)]
user32.RegisterClassW.restype = wintypes.ATOM
user32.CreateWindowExW.argtypes = [wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD, ctypes.c_int,
                                   ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.HWND, wintypes.HMENU,
                                   wintypes.HINSTANCE, wintypes.LPVOID]
user32.CreateWindowExW.restype = wintypes.HWND
user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
user32.DestroyWindow.argtypes = [wintypes.HWND]
user32.RegisterWindowMessageW.argtypes = [wintypes.LPCWSTR]
user32.RegisterWindowMessageW.restype = wintypes.UINT
user32.GetMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT]
user32.TranslateMessage.argtypes = [ctypes.POINTER(wintypes.MSG)]
user32.DispatchMessageW.argtypes = [ctypes.POINTER(wintypes.MSG)]
user32.CreatePopupMenu.restype = wintypes.HMENU
user32.AppendMenuW.argtypes = [wintypes.HMENU, wintypes.UINT, ctypes.c_size_t, wintypes.LPCWSTR]
user32.TrackPopupMenu.argtypes = [wintypes.HMENU, wintypes.UINT, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                  wintypes.HWND, wintypes.LPVOID]
user32.DestroyMenu.argtypes = [wintypes.HMENU]
user32.SetForegroundWindow.argtypes = [wintypes.HWND]
user32.LoadImageW.argtypes = [wintypes.HINSTANCE, wintypes.LPCWSTR, wintypes.UINT, ctypes.c_int, ctypes.c_int,
                              wintypes.UINT]
user32.LoadImageW.restype = wintypes.HANDLE
user32.DestroyIcon.argtypes = [wintypes.HICON]
shell32.Shell_NotifyIconW.argtypes = [wintypes.DWORD, ctypes.POINTER(NOTIFYICONDATAW)]
shell32.Shell_NotifyIconW.restype = wintypes.BOOL
kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
kernel32.GetModuleHandleW.restype = wintypes.HMODULE


def mouse_event_name(lparam):
    """圖示上的滑鼠動作 → 要做什麼：左鍵放開＝截圖、右鍵＝選單，其他（移過去、按下）不理"""
    msg = lparam & 0xFFFF
    if msg == WM_LBUTTONUP:
        return "capture"
    if msg in (WM_RBUTTONUP, WM_CONTEXTMENU):
        return "menu"
    return None


def menu_name_for_id(cmd):
    """TrackPopupMenu 回傳的編號 → 名稱；0（點旁邊取消）或不認得的編號回傳 None"""
    i = cmd - MENU_ID_BASE
    if 0 <= i < len(MENU_ITEMS):
        return MENU_ITEMS[i][0]
    return None


def make_icon_image(size=64):
    """系統匣圖示：深色圓角方塊上一把綠色剪刀（跟工具列的深色、⚡ 的綠色同一套顏色）"""
    from PIL import Image, ImageDraw
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    s = size / 64
    d.rounded_rectangle((2 * s, 2 * s, 62 * s, 62 * s), radius=14 * s, fill=(43, 43, 43, 255),
                        outline=(34, 197, 94, 255), width=max(1, round(3 * s)))
    green, w = (34, 197, 94, 255), max(2, round(5 * s))
    d.line((20 * s, 16 * s, 44 * s, 46 * s), fill=green, width=w)  # 兩片刀刃交叉
    d.line((44 * s, 16 * s, 20 * s, 46 * s), fill=green, width=w)
    for cx in (19, 45):  # 兩個握把圈
        d.ellipse(((cx - 7) * s, 41 * s, (cx + 7) * s, 55 * s), outline=green, width=max(1, round(4 * s)))
    return img


def write_icon_file(folder=None):
    """把圖示存成 .ico（16～64 各一份，Windows 自己挑適合螢幕縮放的那張）；放暫存資料夾，不進專案"""
    path = os.path.join(folder or tempfile.gettempdir(), "截圖工具_系統匣.ico")
    make_icon_image(64).save(path, sizes=[(16, 16), (20, 20), (24, 24), (32, 32), (40, 40), (48, 48), (64, 64)])
    return path


def allow_dark_menus():
    """讓右鍵選單跟著 Windows 深色模式（uxtheme 沒公開的 135、136 號；舊版 Windows 沒有就維持淺色）"""
    try:
        ux = ctypes.WinDLL("uxtheme")
        ux[135](1)  # SetPreferredAppMode(AllowDark)
        ux[136]()   # FlushMenuThemes
    except Exception:
        pass


def native_menu(hwnd):
    """在滑鼠位置跳出 Windows 原生選單，回傳選到的編號（0＝取消）。
    要先把隱藏視窗設成前景，點旁邊選單才會關；之後補一個 WM_NULL（微軟文件寫的系統匣選單作法）"""
    menu = user32.CreatePopupMenu()
    try:
        for i, (name, text) in enumerate(MENU_ITEMS):
            if name is None:
                user32.AppendMenuW(menu, MF_SEPARATOR, 0, None)
            else:
                user32.AppendMenuW(menu, MF_STRING, MENU_ID_BASE + i, text)
        pt = wintypes.POINT()
        user32.GetCursorPos(ctypes.byref(pt))
        user32.SetForegroundWindow(hwnd)
        cmd = user32.TrackPopupMenu(menu, TPM_RIGHTBUTTON | TPM_RETURNCMD | TPM_NONOTIFY, pt.x, pt.y, 0, hwnd, None)
        user32.PostMessageW(hwnd, WM_NULL, 0, 0)
        return cmd
    finally:
        user32.DestroyMenu(menu)


class TrayIcon:
    """shell_notify、pick_menu 可以換掉：測試時不真的在系統匣加圖示、不跳選單"""

    def __init__(self, on_event, tooltip="截圖工具（左鍵截圖、右鍵選單）", shell_notify=None, pick_menu=None,
                 icon_path=None):
        self.on_event = on_event
        self.tooltip = tooltip
        self.shell_notify = shell_notify or shell32.Shell_NotifyIconW
        self.pick_menu = pick_menu or native_menu
        self.icon_path = icon_path
        self.hwnd = None
        self.hicon = None
        self.ready = threading.Event()
        self.thread = None
        self._proc = WNDPROC(self._wndproc)  # 要一直留著參照，不然被回收後 Windows 回呼會當掉
        self._taskbar_created = user32.RegisterWindowMessageW("TaskbarCreated")

    def start(self):
        self.thread = threading.Thread(target=self._run, name="系統匣圖示", daemon=True)
        self.thread.start()
        return self.ready.wait(5) and self.hwnd is not None

    def stop(self):
        """移掉圖示、結束執行緒；沒開成或已經停了都沒關係"""
        if self.hwnd:
            user32.PostMessageW(self.hwnd, WM_CLOSE, 0, 0)
        if self.thread and self.thread is not threading.current_thread():
            self.thread.join(3)

    def _data(self, flags=0):
        nid = NOTIFYICONDATAW()
        nid.cbSize = ctypes.sizeof(NOTIFYICONDATAW)
        nid.hWnd = self.hwnd
        nid.uID = 1
        nid.uFlags = flags
        nid.uCallbackMessage = WM_TRAY
        nid.hIcon = self.hicon
        nid.szTip = self.tooltip[:127]
        return nid

    def _add(self):
        ok = self.shell_notify(NIM_ADD, ctypes.byref(self._data(NIF_MESSAGE | NIF_ICON | NIF_TIP)))
        if not ok:
            log("系統匣圖示加不上去（工作列可能還沒準備好），等檔案總管通知再加")

    def _run(self):
        try:
            allow_dark_menus()
            hinst = kernel32.GetModuleHandleW(None)
            wc = WNDCLASSW()
            wc.lpfnWndProc = self._proc
            wc.hInstance = hinst
            wc.lpszClassName = f"截圖工具系統匣_{id(self)}"
            user32.RegisterClassW(ctypes.byref(wc))
            # 一般的隱藏頂層視窗（不是 message-only）：選單要它當前景視窗，點旁邊才會關
            self.hwnd = user32.CreateWindowExW(0, wc.lpszClassName, "截圖工具系統匣", 0, 0, 0, 0, 0,
                                               None, None, hinst, None)
            if not self.hwnd:
                log(f"系統匣隱藏視窗建不起來：錯誤碼 {ctypes.get_last_error()}")
                return
            try:
                path = self.icon_path or write_icon_file()
                cx, cy = user32.GetSystemMetrics(SM_CXSMICON), user32.GetSystemMetrics(SM_CYSMICON)
                self.hicon = user32.LoadImageW(None, path, IMAGE_ICON, cx, cy, LR_LOADFROMFILE)
            except Exception as ex:
                log(f"系統匣圖示圖檔做不出來，改用預設圖示：{ex!r}")
            self._add()
        finally:
            self.ready.set()
        msg = wintypes.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))

    def _emit(self, name):
        try:
            self.on_event(name)
        except Exception as ex:  # 工具列已經關了之類；圖示本身不能因此掛掉
            log(f"系統匣動作「{name}」轉給工具列失敗：{ex!r}")

    def _wndproc(self, hwnd, msg, wparam, lparam):
        try:
            if msg == WM_TRAY:
                what = mouse_event_name(lparam)
                if what == "capture":
                    self._emit("capture")
                elif what == "menu":
                    name = menu_name_for_id(self.pick_menu(hwnd))
                    if name:
                        self._emit(name)
                return 0
            if msg == self._taskbar_created and msg:  # 檔案總管重開：圖示被清掉，要再加一次
                self._add()
                return 0
            if msg == WM_CLOSE:
                user32.DestroyWindow(hwnd)
                return 0
            if msg == WM_DESTROY:
                self.shell_notify(NIM_DELETE, ctypes.byref(self._data()))
                if self.hicon:
                    user32.DestroyIcon(self.hicon)
                    self.hicon = None
                self.hwnd = None
                user32.PostQuitMessage(0)
                return 0
        except Exception as ex:
            log(f"系統匣訊息處理出錯：{ex!r}")
            return 0
        return user32.DefWindowProcW(hwnd, msg, wparam, lparam)
