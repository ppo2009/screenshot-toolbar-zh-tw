"""工具列的黑盒子：記下每次啟動、怎麼結束、未處理的錯誤和原生當機（使用者：查工具列為什麼一直不見）。

分辨方式（看 工具列黑盒子.txt）：
- 有「收到關閉訊息」→ 有人按 Alt+F4，或別的程式送關閉訊息；
- 沒有關閉訊息，只有「視窗被關閉」→ 按了選單的「結束」或 ✕；
- 下次啟動時寫「上次沒有留下結束紀錄」→ 被強制結束、原生當機、當機斷電或重開機。

只記事件和記憶體用量，不記任何使用者內容。出錯也不能影響工具列本身。
"""
import atexit
import ctypes
import faulthandler
import json
import os
import sys
import threading
import time
import traceback
from ctypes import wintypes

HERE = os.path.dirname(os.path.abspath(__file__))
LOG_FILE = os.path.join(HERE, "工具列黑盒子.txt")
BEAT_SECONDS = 60
MEMORY_EVERY = 60  # 每幾次心跳記一次記憶體到紀錄檔


class _Memory(ctypes.Structure):
    _fields_ = [("cb", wintypes.DWORD), ("faults", wintypes.DWORD), ("peak_working", ctypes.c_size_t),
                ("working", ctypes.c_size_t), ("q1", ctypes.c_size_t), ("q2", ctypes.c_size_t),
                ("q3", ctypes.c_size_t), ("q4", ctypes.c_size_t), ("pagefile", ctypes.c_size_t),
                ("peak_pagefile", ctypes.c_size_t)]


def memory_mb() -> int:
    try:
        psapi = ctypes.WinDLL("psapi")
        kernel = ctypes.WinDLL("kernel32")
        kernel.GetCurrentProcess.restype = wintypes.HANDLE
        psapi.GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD]
        info = _Memory(cb=ctypes.sizeof(_Memory))
        if psapi.GetProcessMemoryInfo(kernel.GetCurrentProcess(), ctypes.byref(info), info.cb):
            return int(info.pagefile / 1024 / 1024)
    except OSError:
        pass
    return -1


class BlackBox:
    def __init__(self, name, log_path=LOG_FILE, beat_path=None):
        self.name, self.log_path = name, log_path
        self.beat_path = beat_path or os.path.join(HERE, f"工具列心跳_{name}.json")
        self.beats = 0
        self._crash_file = None
        # 原生例外另外記：Windows 上 faulthandler 連「已被接住、程式照常在跑」的例外（例如讀輸入框時的 COM 錯誤
        # 0x80040155）也會印成「Windows fatal exception」。直接寫進黑盒子會誤導成當機（11/07～11/11 有 30 筆，
        # 工具列其實一直在跑，踩坑 40）。下次啟動時才依上次有沒有正常結束，決定怎麼寫進黑盒子
        self.native_path = os.path.join(os.path.dirname(self.log_path), f"工具列原生錯誤_{name}.txt")

    def write(self, text):
        try:
            with open(self.log_path, "a", encoding="utf-8") as f:
                f.write(f"{time.strftime('%m/%d %H:%M:%S')} [{self.name}] {text}\n")
        except OSError:
            pass

    def _save_beat(self, clean=False):
        try:
            tmp = self.beat_path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump({"pid": os.getpid(), "time": time.strftime("%m/%d %H:%M:%S"), "mb": memory_mb(),
                           "clean": clean}, f)
            os.replace(tmp, self.beat_path)
        except OSError:
            pass

    def _check_last_run(self):
        try:
            with open(self.beat_path, encoding="utf-8") as f:
                last = json.load(f)
        except (OSError, ValueError):
            last = None
        clean = bool(last and last.get("clean"))
        if last and not clean:
            self.write(f"上次沒有留下結束紀錄：最後活著 {last.get('time')}，記憶體 {last.get('mb')} MB"
                       "（被強制結束、原生當機、電腦當機斷電或重開機）")
        self._report_native(clean or last is None)

    def _report_native(self, clean):
        """把上次的原生例外寫進黑盒子：正常結束的只記次數；沒正常結束的附上最後一次的內容（可能就是當機原因）"""
        try:
            with open(self.native_path, encoding="utf-8", errors="replace") as f:
                text = f.read()
        except OSError:
            return
        heads = [line.strip() for line in text.splitlines() if line.startswith(("Windows fatal exception", "Fatal Python"))]
        if not heads:
            return
        kinds = "、".join(sorted(set(heads)))
        if clean:
            self.write(f"上次執行期間有 {len(heads)} 次已被接住的原生例外（程式照常在跑，不是當機）：{kinds}")
        else:
            last_lines = "\n".join(text.rstrip().splitlines()[-40:])
            self.write(f"上次沒正常結束，最後的原生例外（共 {len(heads)} 次，可能跟結束有關）：\n{last_lines}")

    def start(self):
        self._check_last_run()
        self.write(f"啟動 pid={os.getpid()}")
        self._save_beat()
        try:
            # 原生當機時由系統層直接寫入，要一直開著；每次啟動清空，上次的內容已在 _check_last_run 寫進黑盒子
            self._crash_file = open(self.native_path, "w", encoding="utf-8")
            faulthandler.enable(self._crash_file)
        except (OSError, ValueError):
            pass
        sys.excepthook = self._on_exception
        threading.excepthook = lambda args: self.write(
            "背景執行緒錯誤：" + "".join(traceback.format_exception(args.exc_type, args.exc_value, args.exc_traceback)))
        atexit.register(self._on_exit)

    def _on_exception(self, kind, value, tb):
        self.write("未處理的錯誤：" + "".join(traceback.format_exception(kind, value, tb)))

    def _on_exit(self):
        self.write(f"程式正常結束，記憶體 {memory_mb()} MB")
        self._save_beat(clean=True)

    def watch(self, root):
        root.report_callback_exception = lambda kind, value, tb: self.write(
            "畫面事件錯誤：" + "".join(traceback.format_exception(kind, value, tb)))

        def on_close():
            self.write("收到關閉訊息（Alt+F4 或其他程式）")
            root.destroy()
        root.protocol("WM_DELETE_WINDOW", on_close)
        root.bind("<Destroy>", lambda e: self.write("視窗被關閉") if e.widget is root else None, add="+")
        root.after(BEAT_SECONDS * 1000, self._beat, root)

    def _beat(self, root):
        self.beats += 1
        self._save_beat()
        if self.beats % MEMORY_EVERY == 0:
            self.write(f"記憶體 {memory_mb()} MB")
        root.after(BEAT_SECONDS * 1000, self._beat, root)


def install(name, root):
    box = BlackBox(name)
    box.start()
    box.watch(root)
    return box
