"""Windows 剪貼簿文字讀寫（截圖工具、文字修正共用）。

為什麼不用 Tk 的 clipboard_clear／clipboard_append：2026-10-25 實測在這台電腦（Python 3.14）
clipboard_clear 直接 access violation 當掉，AI 結果根本沒進剪貼簿，Ctrl+V 貼出舊內容。
文字修正原本自己寫的 ctypes 版本沒宣告回傳型別，64 位元下記憶體位址被截斷：讀永遠失敗、寫會先清空再失敗。
這裡用獨立的 WinDLL 物件並宣告完整型別，不影響其他程式對 windll 的設定。
"""
import ctypes
import time
from ctypes import wintypes

CF_UNICODETEXT = 13
GMEM_MOVEABLE = 0x0002

_user32 = ctypes.WinDLL("user32", use_last_error=True)
_kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

_user32.OpenClipboard.argtypes = [wintypes.HWND]
_user32.OpenClipboard.restype = wintypes.BOOL
_user32.CloseClipboard.restype = wintypes.BOOL
_user32.EmptyClipboard.restype = wintypes.BOOL
_user32.GetClipboardData.argtypes = [wintypes.UINT]
_user32.GetClipboardData.restype = wintypes.HANDLE
_user32.SetClipboardData.argtypes = [wintypes.UINT, wintypes.HANDLE]
_user32.SetClipboardData.restype = wintypes.HANDLE
_kernel32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
_kernel32.GlobalAlloc.restype = wintypes.HGLOBAL
_kernel32.GlobalLock.argtypes = [wintypes.HGLOBAL]
_kernel32.GlobalLock.restype = ctypes.c_void_p
_kernel32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
_kernel32.GlobalUnlock.restype = wintypes.BOOL
_kernel32.GlobalFree.argtypes = [wintypes.HGLOBAL]
_kernel32.GlobalFree.restype = wintypes.HGLOBAL


def _open(retries: int = 20) -> bool:
    for _ in range(retries):  # 別的程式剛好開著剪貼簿時，稍等再試
        if _user32.OpenClipboard(None):
            return True
        time.sleep(0.03)
    return False


def get_text() -> str | None:
    """讀剪貼簿文字；沒有文字或打不開回傳 None"""
    if not _open():
        return None
    try:
        handle = _user32.GetClipboardData(CF_UNICODETEXT)
        if not handle:
            return None
        pointer = _kernel32.GlobalLock(handle)
        if not pointer:
            return None
        try:
            return ctypes.wstring_at(pointer)
        finally:
            _kernel32.GlobalUnlock(handle)
    finally:
        _user32.CloseClipboard()


def set_text(text: str) -> bool:
    """把文字放進剪貼簿（資料直接交給 Windows，程式關掉也還在）；成功回傳 True"""
    data = (text + "\0").encode("utf-16-le")
    handle = _kernel32.GlobalAlloc(GMEM_MOVEABLE, len(data))
    if not handle:
        return False
    pointer = _kernel32.GlobalLock(handle)
    if not pointer:
        _kernel32.GlobalFree(handle)
        return False
    ctypes.memmove(pointer, data, len(data))
    _kernel32.GlobalUnlock(handle)
    if not _open():
        _kernel32.GlobalFree(handle)
        return False
    try:
        if not _user32.EmptyClipboard() or not _user32.SetClipboardData(CF_UNICODETEXT, handle):
            _kernel32.GlobalFree(handle)
            return False
        return True  # 成功後這塊記憶體歸 Windows 管，不能 GlobalFree
    finally:
        _user32.CloseClipboard()
