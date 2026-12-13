"""模擬按鍵（Ctrl+C／Ctrl+A／Ctrl+V）與前景視窗、剪貼簿序號（文字修正的「原地潤稿」快捷鍵用）。

用 SendInput 送鍵；獨立 WinDLL 物件、完整型別宣告（64 位元下不截斷，見 clipboard_win.py 的教訓）。
"""
import ctypes
import time
from ctypes import wintypes

_user32 = ctypes.WinDLL("user32", use_last_error=True)

INPUT_KEYBOARD = 1
KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_UNICODE = 0x0004
VK_CONTROL, VK_SHIFT, VK_MENU, VK_LWIN, VK_RWIN = 0x11, 0x10, 0x12, 0x5B, 0x5C
VK_LSHIFT, VK_RSHIFT = 0xA0, 0xA1
VK_NOTHING = 0xE8  # Windows 沒有分配用途的鍵碼，送出去什麼都不會發生
VK = {"A": 0x41, "C": 0x43, "V": 0x56}


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD), ("dwFlags", wintypes.DWORD),
                ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_size_t)]


class MOUSEINPUT(ctypes.Structure):  # 只為了讓 union 大小正確
    _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG), ("mouseData", wintypes.DWORD),
                ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_size_t)]


class _INPUTUNION(ctypes.Union):
    _fields_ = [("ki", KEYBDINPUT), ("mi", MOUSEINPUT)]


class INPUT(ctypes.Structure):
    _fields_ = [("type", wintypes.DWORD), ("u", _INPUTUNION)]


class _LASTINPUTINFO(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.UINT), ("dwTime", wintypes.DWORD)]


_kernel32 = ctypes.WinDLL("kernel32")
_kernel32.GetTickCount.restype = wintypes.DWORD
_user32.GetLastInputInfo.argtypes = [ctypes.POINTER(_LASTINPUTINFO)]
_user32.GetLastInputInfo.restype = wintypes.BOOL
_user32.SendInput.argtypes = [wintypes.UINT, ctypes.POINTER(INPUT), ctypes.c_int]
_user32.SendInput.restype = wintypes.UINT
_user32.GetAsyncKeyState.argtypes = [ctypes.c_int]
_user32.GetAsyncKeyState.restype = ctypes.c_short
_user32.GetForegroundWindow.restype = wintypes.HWND
_user32.GetClipboardSequenceNumber.restype = wintypes.DWORD


def _key(vk: int, up: bool) -> INPUT:
    return INPUT(INPUT_KEYBOARD, _INPUTUNION(ki=KEYBDINPUT(vk, 0, KEYEVENTF_KEYUP if up else 0, 0, 0)))


def send_ctrl(letter: str) -> bool:
    """送出 Ctrl+字母（按下 Ctrl、按下字母、放開字母、放開 Ctrl）"""
    seq = [_key(VK_CONTROL, False), _key(VK[letter], False), _key(VK[letter], True), _key(VK_CONTROL, True)]
    arr = (INPUT * len(seq))(*seq)
    return _user32.SendInput(len(seq), arr, ctypes.sizeof(INPUT)) == len(seq)


def wait_modifiers_released(timeout: float = 2.0) -> bool:
    """等使用者放開 Ctrl／Alt／Shift／Win（快捷鍵還按著時送 Ctrl+C 會變成 Ctrl+Alt+C）"""
    end = time.time() + timeout
    while time.time() < end:
        if not any(_user32.GetAsyncKeyState(k) & 0x8000 for k in (VK_CONTROL, VK_SHIFT, VK_MENU, VK_LWIN, VK_RWIN)):
            return True
        time.sleep(0.02)
    return False


def send_enter() -> bool:
    """送出 Enter。使用者這時按著 Shift（接著要打大寫或標點）會變成 Shift+Enter＝換行而不是送出，
    所以先放開再按回去；一次送進去，中間不會插進別的鍵（踩坑 90）。
    放開和按回去的前後各夾一下沒有功能的鍵：不然輸入法只看到 Shift 按下就放開，會當成「單按 Shift」切換中英"""
    held = [k for k in (VK_LSHIFT, VK_RSHIFT) if _user32.GetAsyncKeyState(k) & 0x8000]
    mask = [_key(VK_NOTHING, False), _key(VK_NOTHING, True)] if held else []
    seq = (mask + [_key(k, True) for k in held] + [_key(0x0D, False), _key(0x0D, True)]
           + [_key(k, False) for k in held] + mask)
    arr = (INPUT * len(seq))(*seq)
    return _user32.SendInput(len(seq), arr, ctypes.sizeof(INPUT)) == len(seq)


def replay_key_down(vk: int, scan: int, hook_flags: int) -> bool:
    """把鍵盤攔截吃掉的那一下「按下」原樣補送（送出把關用，踩坑 55）；放開那一下沒被吃，照常會到"""
    flags = 0x0001 if hook_flags & 0x01 else 0  # 攔截看到的 LLKHF_EXTENDED → KEYEVENTF_EXTENDEDKEY（方向鍵、右邊的 Ctrl 等）
    arr = (INPUT * 1)(INPUT(INPUT_KEYBOARD, _INPUTUNION(ki=KEYBDINPUT(vk, scan, flags, 0, 0))))
    return _user32.SendInput(1, arr, ctypes.sizeof(INPUT)) == 1


def send_unicode(text: str) -> bool:
    """直接送出文字，不經過輸入法，也不動剪貼簿（打字時自動改錯字用）"""
    units = text.encode("utf-16-le")
    seq = []
    for i in range(0, len(units), 2):
        code = int.from_bytes(units[i:i + 2], "little")
        for flags in (KEYEVENTF_UNICODE, KEYEVENTF_UNICODE | KEYEVENTF_KEYUP):
            seq.append(INPUT(INPUT_KEYBOARD, _INPUTUNION(ki=KEYBDINPUT(0, code, flags, 0, 0))))
    arr = (INPUT * len(seq))(*seq)
    return _user32.SendInput(len(seq), arr, ctypes.sizeof(INPUT)) == len(seq)


def modifier_down() -> bool:
    return any(_user32.GetAsyncKeyState(k) & 0x8000 for k in (VK_CONTROL, VK_SHIFT, VK_MENU, VK_LWIN, VK_RWIN))


def only_shift_down() -> bool:
    return bool(_user32.GetAsyncKeyState(VK_SHIFT) & 0x8000) and not any(
        _user32.GetAsyncKeyState(k) & 0x8000 for k in (VK_CONTROL, VK_MENU, VK_LWIN, VK_RWIN))


def last_input_tick() -> int:
    """最後一次按鍵或動滑鼠的時間（只有時間，不知道按了什麼）"""
    info = _LASTINPUTINFO(ctypes.sizeof(_LASTINPUTINFO), 0)
    _user32.GetLastInputInfo(ctypes.byref(info))
    return int(info.dwTime)


def idle_seconds() -> float:
    return ((_kernel32.GetTickCount() - last_input_tick()) & 0xFFFFFFFF) / 1000


def foreground_window() -> int:
    return int(_user32.GetForegroundWindow() or 0)


TERMINAL_CLASSES = {"ConsoleWindowClass", "CASCADIA_HOSTING_WINDOW_CLASS", "PseudoConsoleWindow", "mintty"}
TERMINAL_EXES = {"windowsterminal.exe", "conhost.exe", "openconsole.exe", "mintty.exe", "wezterm-gui.exe",
                 "alacritty.exe"}
_user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
_user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
_kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
_kernel32.OpenProcess.restype = wintypes.HANDLE
_kernel32.QueryFullProcessImageNameW.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR,
                                                 ctypes.POINTER(wintypes.DWORD)]
_kernel32.CloseHandle.argtypes = [wintypes.HANDLE]


def window_class_and_exe(hwnd: int) -> tuple[str, str]:
    """視窗類別名稱、所屬程式檔名（小寫）；拿不到就是空字串"""
    if not hwnd:
        return "", ""
    buf = ctypes.create_unicode_buffer(256)
    _user32.GetClassNameW(hwnd, buf, 256)
    pid = wintypes.DWORD()
    _user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    exe = ""
    handle = _kernel32.OpenProcess(0x1000, False, pid.value)  # PROCESS_QUERY_LIMITED_INFORMATION
    if handle:
        try:
            name, size = ctypes.create_unicode_buffer(1024), wintypes.DWORD(1024)
            if _kernel32.QueryFullProcessImageNameW(handle, 0, name, ctypes.byref(size)):
                exe = name.value.rsplit("\\", 1)[-1].lower()
        finally:
            _kernel32.CloseHandle(handle)
    return buf.value, exe


def is_terminal_window(hwnd: int) -> bool:
    """前景是不是終端機（Windows Terminal、傳統命令視窗、Git Bash…）：那裡的 Ctrl+C 是中斷，不是複製。
    VS Code 等程式裡內嵌的終端機屬於 VS Code 視窗，分辨不出來"""
    cls, exe = window_class_and_exe(hwnd)
    return cls in TERMINAL_CLASSES or exe in TERMINAL_EXES


def clipboard_sequence() -> int:
    """剪貼簿每被寫一次，這個數字就加一；用來判斷 Ctrl+C 有沒有真的複製到東西"""
    return int(_user32.GetClipboardSequenceNumber())
