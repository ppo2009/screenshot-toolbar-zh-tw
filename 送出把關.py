"""送出前把關（董事長 2026-11-04：打字時就要注意錯字，自動幫我改）。

實測他的習慣：注音打完一句，按 Enter 確定後不到 0.8 秒又按 Enter 送出，中間沒有空檔可以改字。
所以用注音打過字之後，Enter 先留住，字改好才放行。

- 只留住 Enter，不記錄按了什麼。Enter 留住期間又按了別的鍵（接著打下一個字），
  先把 Enter 送出、再補送那個鍵，順序不會亂（踩坑 55）。
- 留住期間放開又按一次 Enter，算第二下，放行後照樣補上，不會被當成連發吃掉（踩坑 55）。
- 沒用注音打字（貼上、打英文、遊戲）完全不攔。
- 不管改字那邊發生什麼事，最多留住 GATE_WAIT 秒就放行；Enter 不會不見。
- 工具列結束或當掉時，Windows 會自動移除攔截，鍵盤不受影響。
"""
import ctypes
import threading
from ctypes import wintypes

GATE_WAIT = 2.0
WH_KEYBOARD_LL = 13
WM_KEYDOWN, WM_KEYUP, WM_SYSKEYUP, WM_QUIT = 0x0100, 0x0101, 0x0105, 0x0012
VK_RETURN = 0x0D
LLKHF_INJECTED = 0x10
# Shift／Ctrl／Alt／Win 和切換輸入法的鍵：單獨按不算「接著打字」，不提早放行
MODIFIER_VKS = {0x10, 0x11, 0x12, 0x5B, 0x5C, 0xA0, 0xA1, 0xA2, 0xA3, 0xA4, 0xA5, 0x14, 0x15, 0x19, 0x1C, 0x1D}


class SendGate:
    """決定 Enter 要不要留住；不碰系統，inject、foreground 由外面傳入"""

    def __init__(self, inject, foreground, timeout=GATE_WAIT, timer=threading.Timer):
        self._inject, self._foreground, self._timeout, self._timer_cls = inject, foreground, timeout, timer
        self.active = False       # 現在這段字是用注音打的，還沒檢查
        self.holding = False
        self.wake = threading.Event()
        self._lock = threading.Lock()
        self._timer = None
        self._window = None
        self.queued = 0           # 留住期間又按了幾下 Enter（放開再按的，不含按住連發）

    def _start_timer(self):
        self._timer = self._timer_cls(self._timeout, self.release_all)
        self._timer.daemon = True
        self._timer.start()

    def on_enter(self, again=False) -> bool:
        """Enter 按下時呼叫（在攔截的執行緒裡，要很快）；回傳 True＝留住。
        again＝放開後又按了一次（不是按住不放的連發）"""
        with self._lock:
            if self.holding:
                if again:
                    self.queued += 1
                return True
            if not self.active:
                return False
            self.holding = True
            self._window = self._foreground()
            self._start_timer()
        self.wake.set()
        return True

    def release(self, flush=False):
        """放行一下 Enter；重複呼叫沒關係。切到別的視窗就不送，免得 Enter 按到別的地方。
        後面還有排隊的 Enter：flush＝一次全送；否則再留住下一下，讓改字那邊再看一次（第一下常是確定選字）"""
        with self._lock:
            if not self.holding:
                return
            self.holding = False
            if self._timer is not None:
                self._timer.cancel()
                self._timer = None
            same_window = self._foreground() == self._window
            count, rehold = 1, False
            if not same_window:
                self.queued = 0
            elif flush:
                count, self.queued = 1 + self.queued, 0
            elif self.queued:
                self.queued -= 1
                self.holding = rehold = True
                self._start_timer()
        if same_window:
            for _ in range(count):
                self._inject()
        if rehold:
            self.wake.set()

    def release_all(self):
        """時間到、停止、出錯時用：留住的和排隊的 Enter 全部送出，一下都不能少"""
        self.release(flush=True)


class KeyboardHook:
    """低階鍵盤攔截，自己一條執行緒；平常只比對 Enter，Enter 留住時才看其他鍵"""

    def __init__(self, gate, modifier_down, on_error=lambda text: None, replay=None, shift_only=lambda: False):
        """replay(vk, scan, flags)：把吃掉的那個鍵原樣補送；沒給就不吃其他鍵（舊行為）。
        shift_only()：現在只按著 Shift（打大寫、標點），不算快捷鍵"""
        self._shift_only = shift_only
        self.gate, self._modifier_down, self._on_error, self._replay = gate, modifier_down, on_error, replay
        self._thread = None
        self._thread_id = None
        self._swallow_up = False

    def decide(self, message, vk, flags, scan=0) -> bool:
        """回傳 True＝吃掉這個按鍵"""
        if flags & LLKHF_INJECTED:
            return False
        if vk != VK_RETURN:
            return self._other_key(message, vk, flags, scan)
        if message in (WM_KEYUP, WM_SYSKEYUP) and self._swallow_up:  # 按著 Alt 時放開 Enter 是 SYSKEYUP
            self._swallow_up = False
            return True
        if message != WM_KEYDOWN:
            return False
        if self._modifier_down():  # Shift+Enter 是換行，不是送出；前一下 Enter 還留著就先送它，順序才對
            if self._swallow_up and self.gate.holding:
                return True  # 同一下 Enter 按住不放的連發，不是新的 Shift+Enter
            return self._other_key(message, vk, flags, scan)
        again = not self._swallow_up  # 上一下已經放開了＝新的一下；沒放開＝按住連發
        if self.gate.on_enter(again=again):
            self._swallow_up = True
            return True
        return False

    def _other_key(self, message, vk, flags, scan) -> bool:
        """Enter 留住時又按了一般的鍵＝接著打字：先送 Enter 再補送這個鍵，順序才對。
        有按 Ctrl／Alt／Win 時不動（送出的 Enter 會變成 Ctrl+Enter），照舊放行；只按 Shift 是在打大寫、標點，
        一樣要排在 Enter 後面（送 Enter 的那一下會先放開 Shift，見 keys_win.send_enter）"""
        if (message != WM_KEYDOWN or not self.gate.holding or self._replay is None
                or vk in MODIFIER_VKS or (self._modifier_down() and not self._shift_only())):
            return False
        self.gate.release_all()
        self._replay(vk, scan, flags)
        return True

    def start(self):
        if self._thread and self._thread.is_alive():
            return
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def stop(self):
        if self._thread_id:
            ctypes.WinDLL("user32").PostThreadMessageW(self._thread_id, WM_QUIT, 0, 0)
        self.gate.release_all()

    def _run(self):
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

        class KBD(ctypes.Structure):
            _fields_ = [("vkCode", wintypes.DWORD), ("scanCode", wintypes.DWORD), ("flags", wintypes.DWORD),
                        ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_size_t)]

        lresult = ctypes.c_ssize_t
        proc_type = ctypes.WINFUNCTYPE(lresult, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)
        user32.SetWindowsHookExW.argtypes = [ctypes.c_int, proc_type, wintypes.HINSTANCE, wintypes.DWORD]
        user32.SetWindowsHookExW.restype = wintypes.HHOOK
        user32.CallNextHookEx.argtypes = [wintypes.HHOOK, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM]
        user32.CallNextHookEx.restype = lresult
        user32.UnhookWindowsHookEx.argtypes = [wintypes.HHOOK]
        kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
        kernel32.GetModuleHandleW.restype = wintypes.HMODULE

        hook_box = [None]

        def callback(code, wparam, lparam):
            try:
                if code == 0:
                    key = ctypes.cast(lparam, ctypes.POINTER(KBD)).contents
                    # 平常只有 Enter 要判斷；其他鍵只在 Enter 留住時才看（gate.holding 只是讀一個值，很快）
                    if ((key.vkCode == VK_RETURN or self.gate.holding)
                            and self.decide(wparam, key.vkCode, key.flags, key.scanCode)):
                        return 1
            except Exception:
                pass  # 攔截出錯一律放行：打字不能受影響
            return user32.CallNextHookEx(hook_box[0], code, wparam, lparam)

        native = proc_type(callback)
        self._thread_id = kernel32.GetCurrentThreadId()
        hook_box[0] = user32.SetWindowsHookExW(WH_KEYBOARD_LL, native, kernel32.GetModuleHandleW(None), 0)
        if not hook_box[0]:
            self._on_error(f"送出把關裝不上（錯誤碼 {ctypes.get_last_error()}），改成只在停手時改字")
            return
        msg = wintypes.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            pass
        user32.UnhookWindowsHookEx(hook_box[0])
