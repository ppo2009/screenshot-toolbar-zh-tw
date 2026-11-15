"""螢幕與視窗查詢（從 截圖.pyw 拆出來，2026-11-14 拆檔第 4 批）：整個虛擬桌面多大、滑鼠在哪個螢幕、
螢幕 DPI 與視窗邊框、直接截滑鼠所在螢幕、誰蓋在框選遮罩上面、工作列有沒有蓋住工具列。都是 Windows API，不碰 Tk。"""
import ctypes
import os
from ctypes import wintypes

from PIL import ImageGrab
from 工具紀錄 import log

user32 = ctypes.windll.user32  # 跟主程式是同一個物件（ctypes 會共用），這裡設的 argtypes 兩邊都生效


def virtual_screen():
    return (user32.GetSystemMetrics(76), user32.GetSystemMetrics(77),
            user32.GetSystemMetrics(78), user32.GetSystemMetrics(79))


class MONITORINFO(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT),
                ("rcWork", wintypes.RECT), ("dwFlags", wintypes.DWORD)]


user32.MonitorFromPoint.argtypes = [wintypes.POINT, wintypes.DWORD]
user32.MonitorFromPoint.restype = wintypes.HANDLE
user32.GetMonitorInfoW.argtypes = [wintypes.HANDLE, ctypes.POINTER(MONITORINFO)]


def cursor_monitor_info():
    """滑鼠所在螢幕的 MONITORINFO（rcMonitor＝整個螢幕，rcWork＝扣掉工作列）"""
    pt = wintypes.POINT()
    user32.GetCursorPos(ctypes.byref(pt))
    info = MONITORINFO(cbSize=ctypes.sizeof(MONITORINFO))
    user32.GetMonitorInfoW(user32.MonitorFromPoint(pt, 2), ctypes.byref(info))
    return info


def monitor_dpi_at_cursor():
    """滑鼠所在螢幕的 DPI；查不到就當 96"""
    try:
        pt = wintypes.POINT()
        user32.GetCursorPos(ctypes.byref(pt))
        dx, dy = wintypes.UINT(), wintypes.UINT()
        if ctypes.windll.shcore.GetDpiForMonitor(wintypes.HANDLE(user32.MonitorFromPoint(pt, 2)), 0,
                                                  ctypes.byref(dx), ctypes.byref(dy)) == 0 and dy.value:
            return dy.value
    except (OSError, AttributeError):
        pass
    return 96


def window_frame_heights(dpi):
    """一般視窗的（標題列＋上邊框, 下邊框）高度，實體像素；216 DPI 實測上 65、下 14"""
    try:
        cap, frame, pad = (user32.GetSystemMetricsForDpi(i, dpi) for i in (4, 33, 92))
        return cap + frame + pad, frame + pad
    except (OSError, AttributeError):
        return round(31 * dpi / 96), round(8 * dpi / 96)


def grab_cursor_monitor():
    """直接截滑鼠所在的那個螢幕（遊戲中用，不跳出任何畫面）"""
    r = cursor_monitor_info().rcMonitor
    vx, vy, _, _ = virtual_screen()
    full = ImageGrab.grab(all_screens=True)
    return full.crop((r.left - vx, r.top - vy, r.right - vx, r.bottom - vy))


# --- 蓋在框選遮罩上面的視窗 ---------------------------------------------------
# 工作管理員開「最上層顯示」時，Windows 把它放在比一般置頂視窗更高的一層（z-band），
# 框選遮罩蓋不過它，在它上面按滑鼠也收不到；只能先找出它的位置，讓人按 Enter 直接截它
ZBID_DESKTOP = 1  # 一般視窗（含置頂視窗）所在的層
DWMWA_EXTENDED_FRAME_BOUNDS, DWMWA_CLOAKED = 9, 14
MIN_COVER_SIZE = 80


def pick_covering_windows(windows, own_pid):
    """從 [(標題, 層, 矩形, 看得見, 被隱藏, pid)] 挑出蓋在遮罩上面、真的看得到的視窗，順序照原本（最上面的在前）"""
    out = []
    for title, band, rect, visible, cloaked, pid in windows:
        l, t, r, b = rect
        if (band > ZBID_DESKTOP and visible and not cloaked and pid != own_pid and title
                and r - l >= MIN_COVER_SIZE and b - t >= MIN_COVER_SIZE):
            out.append((title, rect))
    return out


def _list_top_windows():
    dwm = ctypes.windll.dwmapi
    get_band = user32.GetWindowBand  # 沒公開的 API，Windows 8 起才有
    get_band.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    found = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def each(hwnd, _):
        band = wintypes.DWORD(0)
        if not get_band(hwnd, ctypes.byref(band)) or band.value <= ZBID_DESKTOP:
            return True
        cloaked = wintypes.DWORD(0)
        dwm.DwmGetWindowAttribute(wintypes.HWND(hwnd), DWMWA_CLOAKED, ctypes.byref(cloaked), 4)
        rect = wintypes.RECT()
        dwm.DwmGetWindowAttribute(wintypes.HWND(hwnd), DWMWA_EXTENDED_FRAME_BOUNDS,
                                  ctypes.byref(rect), ctypes.sizeof(rect))
        title = ctypes.create_unicode_buffer(256)
        user32.GetWindowTextW(hwnd, title, 256)
        pid = wintypes.DWORD(0)
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        found.append((title.value, band.value, (rect.left, rect.top, rect.right, rect.bottom),
                      bool(user32.IsWindowVisible(hwnd)) and not user32.IsIconic(hwnd),
                      bool(cloaked.value), pid.value))
        return True

    user32.EnumWindows(each, 0)
    return found


user32.GetTopWindow.argtypes = [wintypes.HWND]
user32.GetTopWindow.restype = wintypes.HWND
user32.FindWindowW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR]
user32.FindWindowW.restype = wintypes.HWND
GW_HWNDNEXT = 2


def taskbar_covers(hwnd, api=None):
    """主螢幕工作列（Shell_TrayWnd）是不是疊在 hwnd 上面、而且兩個有重疊。查不到一律當沒有（不亂拉）。
    工具列釘在工作列上時，切換程式 Windows 會把工作列拉到置頂群的最上面蓋住它（踩坑 52）"""
    api = api or user32
    tray = api.FindWindowW("Shell_TrayWnd", None)
    if not tray or not hwnd:
        return False
    a, b = wintypes.RECT(), wintypes.RECT()
    if not api.GetWindowRect(hwnd, ctypes.byref(a)) or not api.GetWindowRect(tray, ctypes.byref(b)):
        return False
    if a.right <= b.left or a.left >= b.right or a.bottom <= b.top or a.top >= b.bottom:
        return False  # 沒疊在工作列上（沒釘在工作列上的人都走這裡）
    h = api.GetTopWindow(None)
    for _ in range(500):  # 從最上面往下數，先碰到工作列＝被蓋住；先碰到自己＝沒有
        if not h or h == hwnd:
            return False
        if h == tray:
            return True
        h = api.GetWindow(h, GW_HWNDNEXT)
    return False


def windows_above_overlay():
    """蓋在框選遮罩上面的視窗 [(標題, (左, 上, 右, 下))]，虛擬桌面實體像素；查不到就當沒有"""
    try:
        return pick_covering_windows(_list_top_windows(), os.getpid())
    except Exception as e:
        log(f"查最上層視窗失敗：{e!r}")
        return []
