"""工具列的黑盒子：記下每次啟動、怎麼結束、未處理的錯誤和原生當機（董事長：查工具列為什麼一直不見）。

分辨方式（看 工具列黑盒子.txt）：
- 有「收到關閉訊息」→ 有人按 Alt+F4，或別的程式送關閉訊息；
- 沒有關閉訊息，只有「視窗被關閉」→ 按了選單的「結束」或 ✕；
- 下次啟動時寫「上次沒有留下結束紀錄」→ 後面會接著查 Windows 系統紀錄的結果（2026-12-02）：
  電腦關機或重開、電腦當機或斷電（都不是工具列的問題），或電腦沒關機＝工具列自己不見了（被強制結束或原生當機）。

只記事件和記憶體用量，不記任何使用者內容。出錯也不能影響工具列本身。
"""
import atexit
import calendar
import ctypes
import faulthandler
import json
import os
import re
import subprocess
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


# --- 上次沒留下結束紀錄：查 Windows 系統紀錄，說清楚是電腦關機、斷電，還是工具列自己不見（2026-12-02）-------------
# 11/24～12/01 有 5 筆，每筆都要人工查系統事件：4 筆正常關機或重開、1 筆整台斷電，沒有一筆是工具列自己掉的
GAP_UNKNOWN = "（被強制結束、原生當機、電腦當機斷電或重開機）"
GAP_QUERY = ("*[System[((Provider[@Name='EventLog'] and (EventID=6006 or EventID=6008))"
             " or (Provider[@Name='User32'] and EventID=1074)"
             " or (Provider[@Name='Microsoft-Windows-Kernel-Power'] and EventID=41))"
             " and TimeCreated[@SystemTime>='{since}']]]")
CRASH_EVENTS = {41, 6008}  # 當機、斷電：要等下次開機才記，時間是開機時間
SHUTDOWN_SLACK = 180  # 最後心跳到關機紀錄差幾秒內，算「工具列跟著關機結束」；心跳每 60 秒一次，實測差 28～40 秒


def _utc_epoch(stamp):
    return calendar.timegm(time.strptime(stamp[:19], "%Y-%m-%dT%H:%M:%S"))


def system_events_since(ts, run=subprocess.run):
    """Windows 系統紀錄裡 ts（epoch 秒）之後的關機、當機事件 [(事件號, 時間)]，照時間先後；查不到回傳 None。
    用內建的 wevtutil，一般使用者就能讀，實測 0.2 秒；不跳視窗，最多等 5 秒，不拖慢開機"""
    since = time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime(ts))
    try:
        out = run(["wevtutil", "qe", "System", "/q:" + GAP_QUERY.format(since=since), "/c:20", "/f:xml"],
                  capture_output=True, timeout=5, creationflags=subprocess.CREATE_NO_WINDOW)
    except (OSError, subprocess.SubprocessError):
        return None
    if out.returncode != 0:
        return None
    xml = out.stdout.decode("utf-8", "replace")
    found = re.findall(r"<EventID[^>]*>(\d+)</EventID>.*?<TimeCreated SystemTime='([^']+)'", xml, re.S)
    return sorted(((int(eid), _utc_epoch(stamp)) for eid, stamp in found), key=lambda e: e[1])


def explain_gap(last_ts, events):
    """接在「上次沒有留下結束紀錄」後面的說明；看最後一次心跳之後，系統紀錄的第一件事"""
    if events is None:
        return GAP_UNKNOWN
    if not events:
        return "：這段時間電腦沒有關機或當機紀錄，是工具列自己不見了（被強制結束或原生當機）"
    kind, at = events[0]
    when = time.strftime("%m/%d %H:%M:%S", time.localtime(at))
    if kind in CRASH_EVENTS:
        return f"：電腦當機或斷電（{when} 重新開機時記錄），工具列跟著結束，不是工具列的問題"
    if at - last_ts <= SHUTDOWN_SLACK:
        return f"：電腦在 {when} 關機或重開，工具列跟著結束，不是工具列的問題"
    return f"：工具列先不見了，電腦到 {when} 才關機——是工具列自己不見（被強制結束或原生當機）"


NATIVE_HEADS = ("Windows fatal exception", "Fatal Python")
NATIVE_LIMIT = 40


def native_excerpt(text, limit=NATIVE_LIMIT):
    """最後一次原生例外的重點：例外代碼那行一定留著，再接碰到例外的那條執行緒（Current thread）。
    原本只取整個檔最後 40 行，執行緒一多，最重要的代碼那行就被截掉（11/25 那筆就看不出是哪種例外，2026-12-02）"""
    lines = text.rstrip().splitlines()
    starts = [i for i, line in enumerate(lines) if line.startswith(NATIVE_HEADS)]
    block = lines[starts[-1]:] if starts else lines
    if len(block) <= limit:
        return "\n".join(block)
    keep = [block[0]]
    current = next((i for i, line in enumerate(block) if line.startswith("Current thread")), None)
    if current is not None:
        keep.append("")
        for line in block[current:]:
            if not line.strip():
                break
            keep.append(line)
    keep = keep[:limit - 1]
    keep.append(f"（其他執行緒共 {len(block) - len(keep)} 行略過）")
    return "\n".join(keep)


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
                json.dump({"pid": os.getpid(), "time": time.strftime("%m/%d %H:%M:%S"), "ts": time.time(),
                           "mb": memory_mb(), "clean": clean}, f)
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
            ts = last.get("ts")  # 舊版心跳檔沒有 ts：照舊寫法，不去查
            why = explain_gap(ts, system_events_since(ts)) if isinstance(ts, (int, float)) else GAP_UNKNOWN
            self.write(f"上次沒有留下結束紀錄：最後活著 {last.get('time')}，記憶體 {last.get('mb')} MB{why}")
        self._report_native(clean or last is None)

    def _report_native(self, clean):
        """把上次的原生例外寫進黑盒子：正常結束的只記次數；沒正常結束的附上最後一次的內容（可能就是當機原因）"""
        try:
            with open(self.native_path, encoding="utf-8", errors="replace") as f:
                text = f.read()
        except OSError:
            return
        heads = [line.strip() for line in text.splitlines() if line.startswith(NATIVE_HEADS)]
        if not heads:
            return
        kinds = "、".join(sorted(set(heads)))
        if clean:
            self.write(f"上次執行期間有 {len(heads)} 次已被接住的原生例外（程式照常在跑，不是當機）：{kinds}")
        else:
            self.write(f"上次沒正常結束，最後的原生例外（共 {len(heads)} 次，可能跟結束有關）：\n{native_excerpt(text)}")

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
