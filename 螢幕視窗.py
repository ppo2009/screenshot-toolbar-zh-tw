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
user32.IsWindowVisible.argtypes = [wintypes.HWND]  # 沒寫的話把手會被當成 32 位元整數


def cursor_monitor_info():
    """滑鼠所在螢幕的 MONITORINFO（rcMonitor＝整個螢幕，rcWork＝扣掉工作列）"""
    pt = wintypes.POINT()
    user32.GetCursorPos(ctypes.byref(pt))
    info = MONITORINFO(cbSize=ctypes.sizeof(MONITORINFO))
    user32.GetMonitorInfoW(user32.MonitorFromPoint(pt, 2), ctypes.byref(info))
    return info


def monitor_info_at(x, y):
    """(x, y)（虛擬桌面實體像素）所在螢幕的 MONITORINFO；點在空白區就用最近的螢幕"""
    info = MONITORINFO(cbSize=ctypes.sizeof(MONITORINFO))
    user32.GetMonitorInfoW(user32.MonitorFromPoint(wintypes.POINT(int(x), int(y)), 2), ctypes.byref(info))
    return info


def desktop_folder():
    """桌面的實際位置：開了 OneDrive 備份的電腦，桌面不在「使用者資料夾\\Desktop」"""
    buf = ctypes.create_unicode_buffer(260)
    if ctypes.windll.shell32.SHGetFolderPathW(None, 0x10, None, 0, buf) != 0:  # CSIDL_DESKTOPDIRECTORY
        raise OSError("找不到桌面資料夾")
    return buf.value


def dont_steal_focus(window):
    """提示小視窗不拿走焦點、不出現在工作列和 Alt+Tab：董事長在別的程式打字時，跳提示不能打斷他。
    要在視窗還藏著（withdraw）的時候呼叫"""
    window.update_idletasks()
    hwnd = wintypes.HWND(int(window.wm_frame(), 16))
    style = user32.GetWindowLongW(hwnd, -20)  # GWL_EXSTYLE
    user32.SetWindowLongW(hwnd, -20, style | 0x08000000 | 0x80)  # WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW


def after_if_alive(widget, ms, fn):
    """過一會兒再改 widget；那時視窗已經關掉就不做，不會丟出 TclError。掛在主視窗上，視窗關掉也不會留下無效的呼叫"""
    widget._root().after(ms, lambda: fn() if widget.winfo_exists() else None)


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


# --- 框選時自動框住滑鼠下的視窗（2026-11-24）-----------------------------------------
# 實測 Windows 11：輸入法（TextInputHost）、設定、命令選擇區等都留著一個整個螢幕大、「看得見」但被隱藏（cloaked）的
# 視窗，不排掉的話滑鼠移到哪都會框到整個螢幕；桌面本身（Progman／WorkerW）也不算，點在桌面上照舊等於取消
SNAP_SKIP_CLASSES = {"Progman", "WorkerW"}
MIN_SNAP_SIZE = 40
WS_EX_TRANSPARENT = 0x20  # 滑鼠會穿過去的覆蓋層（例如錄影、遊戲的浮動層）


def pick_snap_windows(windows, own_pid):
    """[(類別, 矩形, 看得見, 被隱藏, 穿透, pid)]（由上而下）→ 可以點選截圖的視窗矩形，順序不變"""
    out = []
    for cls, rect, visible, cloaked, transparent, pid in windows:
        l, t, r, b = rect
        if (visible and not cloaked and not transparent and pid != own_pid and cls not in SNAP_SKIP_CLASSES
                and r - l >= MIN_SNAP_SIZE and b - t >= MIN_SNAP_SIZE):
            out.append(rect)
    return out


def window_at(rects, x, y):
    """(x, y) 上最上面的那個視窗矩形；沒有就 None"""
    for rect in rects:
        l, t, r, b = rect
        if l <= x < r and t <= y < b:
            return rect
    return None


def _list_snap_windows():
    dwm = ctypes.windll.dwmapi
    found = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def each(hwnd, _):  # EnumWindows 的順序就是由上而下
        cloaked = wintypes.DWORD(0)
        dwm.DwmGetWindowAttribute(wintypes.HWND(hwnd), DWMWA_CLOAKED, ctypes.byref(cloaked), 4)
        rect = wintypes.RECT()  # 用 DWM 的範圍：不含 Windows 10/11 看不見的外框，框起來剛好貼齊
        dwm.DwmGetWindowAttribute(wintypes.HWND(hwnd), DWMWA_EXTENDED_FRAME_BOUNDS,
                                  ctypes.byref(rect), ctypes.sizeof(rect))
        cls = ctypes.create_unicode_buffer(256)
        user32.GetClassNameW(hwnd, cls, 256)
        pid = wintypes.DWORD(0)
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        found.append((cls.value, (rect.left, rect.top, rect.right, rect.bottom),
                      bool(user32.IsWindowVisible(hwnd)) and not user32.IsIconic(hwnd), bool(cloaked.value),
                      bool(user32.GetWindowLongW(hwnd, -20) & WS_EX_TRANSPARENT), pid.value))
        return True

    user32.EnumWindows(each, 0)
    return found


def snap_windows():
    """框選畫面打開當下，可以點選截圖的視窗矩形（由上而下，虛擬桌面實體像素）；查不到就當沒有，照舊只能拖曳"""
    try:
        return pick_snap_windows(_list_snap_windows(), os.getpid())
    except Exception as e:
        log(f"查視窗位置失敗：{e!r}")
        return []


# --- 深色標題列（2026-12-02）-----------------------------------------------------------------
# 董事長的 Windows 是深色模式，工具的視窗內容也是深色（#2b2b2b），但 Tk 開的視窗標題列預設是淺灰（實測 243,243,243）
DWMWA_USE_IMMERSIVE_DARK_MODE = 20
SWP_FRAME_ONLY = 0x0001 | 0x0002 | 0x0004 | 0x0010 | 0x0020  # 不動位置、大小、上下順序，不搶焦點，只重畫外框


def dark_title_bar(win, dwm=None):
    """把視窗標題列改成深色；舊版 Windows 不支援、視窗已關等任何狀況都只回傳 False，不能影響視窗本身"""
    try:
        win.update_idletasks()
        hwnd = int(win.wm_frame(), 16)  # 要設在外框上：外框跟 winfo_id 是兩個不同的視窗（實測）
        if hwnd == win.winfo_id():  # 還沒顯示過的視窗沒有外框，wm_frame 回傳內層；設了 Windows 也回成功，但沒用（實測）
            return False
        dwm = dwm or ctypes.windll.dwmapi
        on = ctypes.c_int(1)
        if dwm.DwmSetWindowAttribute(wintypes.HWND(hwnd), DWMWA_USE_IMMERSIVE_DARK_MODE, ctypes.byref(on),
                                     ctypes.sizeof(on)) != 0:
            return False
        user32.SetWindowPos(hwnd, None, 0, 0, 0, 0, SWP_FRAME_ONLY)  # 已經顯示的視窗要重畫外框才會變
        return True
    except Exception:
        return False


def dark_title_bar_soon(win):
    """視窗真的顯示出來時（Map）才設深色：不提早把視窗叫出來，建好就藏起來的視窗也不會閃一下；
    已經顯示的（例如編輯畫面在 __init__ 裡就擺好了）等閒下來就設。重複設沒關係"""
    def apply(event=None):
        if event is None or event.widget is win:  # 子元件的 Map 也會傳上來，只管視窗本身
            dark_title_bar(win)
    win.bind("<Map>", apply, add="+")
    if win.winfo_ismapped():
        win.after_idle(apply)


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
