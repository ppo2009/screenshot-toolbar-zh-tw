"""LINE 風格的截圖小工具（Windows）：工具列本體。啟動入口是旁邊的 截圖.pyw（只呼叫 main()）；
這支是一般的 .py，可以直接 import 工具列（2026-11-15 從 截圖.pyw 搬過來，保哥建議第 5 條）

- 桌面浮動小工具列：「截圖」按鈕 + ▾ 下拉選單
- 全域快捷鍵 Ctrl+Shift+S（同 LINE 電腦版）
- Ctrl+Shift+A：直接截滑鼠所在的整個螢幕，不跳畫面（遊戲中用，嗶一聲代表成功）
- 拖曳選取範圍 → 自動複製到剪貼簿，並存成 PNG 到「圖片\\截圖」
- Esc 或滑鼠右鍵取消
- 「⏺ 錄影」/ Ctrl+Shift+R：用 ffmpeg 錄畫面＋電腦聲音（10/30 起不用 OBS，它在這台電腦抓不到畫面）
- 工作列不放按鈕，右下角系統匣有剪刀圖示：左鍵截圖、右鍵小選單（系統匣.py，2026-12-08）
- 「🔄 重整」/ Ctrl+Shift+F5：先問過你，再把 Claude、Codex 完整關掉重開（MOD、技能、對話都會重新載入）
"""
import ctypes
import importlib.util
import io
import json
import os
import shutil
import queue
import subprocess
import sys
import threading
import time
import tkinter as tk
from tkinter import messagebox, simpledialog
import winsound
from ctypes import wintypes
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "lib"))  # 套件都放在旁邊的 lib 資料夾
sys.path.insert(0, HERE)

import claude_ai  # noqa: E402  AI 看圖（和文字修正共用）
import clipboard_win  # noqa: E402  剪貼簿文字（和文字修正共用）
import 黑盒子  # noqa: E402  記下啟動、結束方式和錯誤，查工具列為什麼不見
from 工具紀錄 import log  # noqa: E402  寫進 重整紀錄.txt
# 下面「import 整個模組」那幾行（錄影、文字辨識…）本檔沒直接用，但測試用 mod.錄影 這種方式取用，不能刪（F401）
import 錄影  # noqa: E402, F401  範圍錄影、錄完加字幕
from 錄影 import (VIDEO_DIR, RecordError, RegionRecorder, leftover_recordings, make_subtitles,  # noqa: E402
                  recover_recording)
import 文字辨識  # noqa: E402, F401  OCR、文字擷取視窗
from 文字辨識 import OCR_FAIL_PREFIX, TextWindow, run_ocr_async  # noqa: E402
import AI對話  # noqa: E402, F401  AI 看圖對話視窗、縮圖、讀網頁
from AI對話 import ChatWindow, fetch_url_text, image_to_ai_png  # noqa: E402
import 螢幕視窗  # noqa: E402, F401  螢幕、視窗查詢（Windows API）
from 螢幕視窗 import cursor_monitor_info, grab_cursor_monitor, taskbar_covers  # noqa: E402
import 選取畫面  # noqa: E402, F401  框選範圍的全螢幕遮罩
from 選取畫面 import Selector  # noqa: E402
import 編輯畫面  # noqa: E402, F401  截圖後的編輯畫面
from 編輯畫面 import SAVE_DIR, Editor  # noqa: E402  SAVE_DIR 定義在那裡（編輯畫面另存新檔也要用）
from 釘圖 import PinWindow  # noqa: E402  框完的「📌 釘圖」
from 系統匣 import TrayIcon  # noqa: E402  右下角隱藏圖示區的截圖圖示
import 自動更新  # noqa: E402  GitHub 自動上傳、自動更新

user32 = ctypes.windll.user32
kernel32 = ctypes.windll.kernel32
try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    user32.SetProcessDPIAware()

TOOLBAR_POS_FILE = os.path.join(HERE, "toolbar_pos.json")
HOTKEY_ID, HOTKEY_FULL_ID, HOTKEY_REC_ID, HOTKEY_RELOAD_ID = 1, 2, 3, 4
MOD_CONTROL, MOD_SHIFT, VK_S, VK_A, VK_R = 0x0002, 0x0004, 0x53, 0x41, 0x52
MOD_NOREPEAT = 0x4000
VK_F5 = 0x74


def save_capture_image(img, folder=None):
    folder = folder or SAVE_DIR
    os.makedirs(folder, exist_ok=True)
    stem = datetime.now().strftime("截圖_%Y%m%d_%H%M%S_%f")
    sequence = 0
    while True:
        suffix = f"_{sequence}" if sequence else ""
        path = os.path.join(folder, f"{stem}{suffix}.png")
        try:
            output = open(path, "xb")
        except FileExistsError:
            sequence += 1
            continue
        with output:
            img.save(output, format="PNG")
        return path


# --- 剪貼簿 ---------------------------------------------------------------
kernel32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
kernel32.GlobalAlloc.restype = wintypes.HGLOBAL
kernel32.GlobalLock.argtypes = [wintypes.HGLOBAL]
kernel32.GlobalLock.restype = ctypes.c_void_p
kernel32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
kernel32.GlobalFree.argtypes = [wintypes.HGLOBAL]
kernel32.GlobalFree.restype = wintypes.HGLOBAL
user32.OpenClipboard.argtypes = [wintypes.HWND]
user32.SetClipboardData.argtypes = [wintypes.UINT, wintypes.HANDLE]
user32.SetClipboardData.restype = wintypes.HANDLE
user32.GetParent.argtypes = [wintypes.HWND]
user32.GetParent.restype = wintypes.HWND
user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
user32.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int,
                                ctypes.c_int, ctypes.c_int, ctypes.c_uint]
user32.GetWindow.argtypes = [wintypes.HWND, wintypes.UINT]
user32.GetWindow.restype = wintypes.HWND
user32.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
user32.GetWindowLongW.restype = wintypes.DWORD
user32.GetForegroundWindow.restype = wintypes.HWND
user32.SetForegroundWindow.argtypes = [wintypes.HWND]
user32.GetDpiForWindow.argtypes = [wintypes.HWND]
user32.GetDpiForWindow.restype = wintypes.UINT
user32.IsIconic.argtypes = [wintypes.HWND]
user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
SW_SHOWNOACTIVATE = 4  # 還原被最小化的視窗，但不搶焦點


def rescale_widget_fonts(root, scaling):
    """改 Tk 字體縮放並讓 root 底下所有元件照新縮放重排。
    同一種字體 Tk 共用一份算好的尺寸，只要還有元件拿著舊字就會一直沿用，所以要全部先放掉、再一起設回"""
    root.tk.call("tk", "scaling", scaling)
    fonts, stack = [], [root]
    while stack:
        w = stack.pop()
        stack.extend(w.winfo_children())
        try:
            fonts.append((w, w.cget("font")))
        except tk.TclError:
            continue
    for w, _ in fonts:
        w.configure(font="TkDefaultFont")
    for w, spec in fonts:
        w.configure(font=spec)
    root.update_idletasks()


def copy_image_to_clipboard(img, owner):
    buf = io.BytesIO()
    img.convert("RGB").save(buf, "BMP")
    data = buf.getvalue()[14:]  # 去掉 BMP 檔頭，剩下 DIB
    handle = kernel32.GlobalAlloc(0x0002, len(data))
    if not handle:
        return False
    opened = transferred = False
    try:
        pointer = kernel32.GlobalLock(handle)
        if not pointer:
            return False
        try:
            ctypes.memmove(pointer, data, len(data))
        finally:
            kernel32.GlobalUnlock(handle)
        for _ in range(10):
            if user32.OpenClipboard(owner):
                opened = True
                break
            time.sleep(0.05)
        if not opened or not user32.EmptyClipboard():
            return False
        if not user32.SetClipboardData(8, handle):
            return False
        transferred = True
        return True
    finally:
        if opened:
            user32.CloseClipboard()
        if not transferred:
            kernel32.GlobalFree(handle)


# 螢幕與視窗查詢（虛擬桌面、滑鼠所在螢幕、DPI、蓋在遮罩上的視窗、工作列）：搬到 螢幕視窗.py（2026-11-14 拆檔第 4 批）
TASKBAR_CHECK_MS = 500  # 被工作列蓋住後多久拉回來；只查十幾個視窗的上下順序，很便宜
QUICK_CHECK_MS = 1000       # 工具列被 Windows 搬動後，每隔多久檢查一次（踩坑 53）
QUICK_CHECK_SECONDS = 15    # 最後一次被搬動後再連查多久；喚醒的過渡狀態實測 1～2 秒


# --- 重新啟動 Claude / Codex ----------------------------------------------
# 只按 F5 重整畫面時，已開著的對話不會把 MOD 重新接回來，所以兩邊都改成整個關掉再重開
APPS = {
    "Claude": {"procs": r"Get-Process claude -EA SilentlyContinue | Where-Object Path -like '*\WindowsApps\Claude_*'",
               "id": r"shell:AppsFolder\Claude_pzs8sxrjxfjjc!Claude",
               "warn": "正在工作的 Claude 對話會中斷；從專案開始的對話，重開後會接著原本的進度。"},
    "Codex": {"procs": "Get-Process ChatGPT -EA SilentlyContinue | Where-Object Path -like '*OpenAI.Codex*'",
              "id": r"shell:AppsFolder\OpenAI.Codex_2p2nqsd0c76g0!App",
              "warn": "正在執行的 Codex 任務會中斷。"},
}
# 寫紀錄的 log() 搬到 工具紀錄.py（錄影.py 也要用）

def log_once(owner, where, ex):
    """背景檢查出錯：不能讓工具列掛掉，但要留下線索。同一個地方、同一種錯只記一次，
    這些檢查每 0.5～10 秒跑一次，每次都記會把紀錄洗掉（2026-11-14 四原則整理，原本是 except: pass）。
    記過哪些錯存在 owner（工具列）自己身上，不放全域變數（2026-11-15）"""
    seen = owner.__dict__.setdefault("_logged_once", set())
    key = (where, type(ex).__name__, str(ex)[:120])
    if key in seen:
        return
    seen.add(key)
    log(f"{where}出錯（之後同樣的錯不再記）：{ex!r}")



HOTKEYS = [(HOTKEY_ID, VK_S, "Ctrl+Shift+S 截圖"), (HOTKEY_FULL_ID, VK_A, "Ctrl+Shift+A 全螢幕"),
           (HOTKEY_REC_ID, VK_R, "Ctrl+Shift+R 錄影"), (HOTKEY_RELOAD_ID, VK_F5, "Ctrl+Shift+F5 重開 AI")]


def register_hotkeys(register=None):
    """註冊全域快捷鍵；被別的程式佔用會失敗，寫進紀錄，查「快捷鍵沒反應」時才有線索。回傳失敗的名稱"""
    register = register or user32.RegisterHotKey
    # MOD_NOREPEAT：按住不放時鍵盤會自動重複，沒加的話會連截好幾張、剛開始錄影就被停掉（踩坑 36）
    mods = MOD_CONTROL | MOD_SHIFT | MOD_NOREPEAT
    failed = [name for hid, vk, name in HOTKEYS if not register(None, hid, mods, vk)]
    if failed:
        log(f"快捷鍵註冊失敗（可能被別的程式佔用，或舊的截圖工具還在跑）：{'、'.join(failed)}")
    return failed


def _ps(cmd):
    return subprocess.run(["powershell", "-NoProfile", "-Command", cmd], capture_output=True, text=True,
                          errors="replace", timeout=30, creationflags=subprocess.CREATE_NO_WINDOW).stdout.strip()


def app_running(name):
    return _ps(f"@({APPS[name]['procs']}).Count -gt 0") == "True"


def restart_app(name):
    """關掉程式（含系統匣）再重新開啟，MOD、技能、對話都會重新載入"""
    _ps(f"{APPS[name]['procs']} | Stop-Process -Force")
    for _ in range(20):
        if not app_running(name):
            break
        time.sleep(0.5)
    else:  # 沒關掉就開，只會叫出舊視窗，什麼都沒重新載入
        raise RuntimeError(f"{name} 關不掉")
    time.sleep(1)
    os.startfile(APPS[name]["id"])


# --- 範圍錄影、錄完加字幕：搬到 錄影.py（2026-11-14 拆檔第 2 批）--------------------


DICT_FILE = os.path.join(HERE, "修正詞庫.json")
SAMPLE_DICT_FILE = os.path.join(HERE, "修正詞庫_範例.json")


def ensure_dict_file(path=DICT_FILE, sample=SAMPLE_DICT_FILE):
    """新電腦第一次開：還沒有自己的修正詞庫，就從範例複製一份；錯字學習之後往這份加詞。已經有就不動（規格第 10 節第 9 條）"""
    if os.path.exists(path):
        return False
    try:
        shutil.copyfile(sample, path)
    except OSError as ex:
        log(f"修正詞庫建不起來，先用空詞庫：{type(ex).__name__}")
        return False
    log("第一次開：從 修正詞庫_範例.json 建好修正詞庫")
    return True


def load_text_tools():
    spec = importlib.util.spec_from_file_location("文字修正", os.path.join(HERE, "文字修正.pyw"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def recording_now(toolbar):
    """在錄、或 ffmpeg 剛自己結束還沒收尾（最多半秒）：這時再開一支會蓋掉還沒存好的那支"""
    return toolbar.region_rec.is_recording() or toolbar.__dict__.get("rec_since") is not None


def quiet_beep(frequency, duration=0):
    """提示音失敗（沒有音效裝置）不能影響錄影流程；frequency 是 None 代表錯誤提示音"""
    try:
        if frequency is None:
            winsound.MessageBeep(winsound.MB_ICONHAND)
        else:
            winsound.Beep(frequency, duration)
    except RuntimeError:
        pass


# --- 選取範圍的全螢幕遮罩：搬到 選取畫面.py（2026-11-14 拆檔第 4 批）--------------------


# --- 文字擷取：搬到 文字辨識.py；AI 看圖對話、讀網頁：搬到 AI對話.py（2026-11-14 拆檔第 3 批）---


# 工具列只留剪刀（董事長 2026-11-04）：截字、翻譯、白話、錄影都在框完後的工具排裡
TOOLBAR_ROWS = [["btn"]]
# 這些平常藏起來，有事才出現：錄影中要看秒數、按停止；截字和 AI 處理中要看得到進度
STATUS_BUTTONS = ["rec_btn", "ocr_btn", "trans_btn", "explain_btn"]
AI_BUTTON_TEXT = {"翻譯": "🌐 翻譯", "白話解釋": "💬 白話"}  # 工具列一鍵 AI 按鈕：模式 → 按鈕上的字
# ▾ 選單的顏色：跟工具列同一套深色；滑過去的那一項用 ⚡ 的深綠，勾選記號用亮綠
MENU_COLORS = {"background": "#2b2b2b", "foreground": "#e6e6e6", "activeBackground": "#166534",
               "activeForeground": "#ffffff", "selectColor": "#22c55e", "disabledForeground": "#777777",
               "relief": "flat", "activeBorderWidth": 0}
TOOLBAR_BORDER = "#4a4a4a"  # 工具列外圍一圈細框：深色桌布、深色視窗前面也看得出邊界

# --- 截圖後的編輯畫面：搬到 編輯畫面.py（2026-11-14 拆檔第 5 批）--------------------




class Toolbar(tk.Tk):
    BG, FG, HOVER = "#2b2b2b", "#e6e6e6", "#3a3a3a"

    def __init__(self):
        super().__init__()
        self._font_scaling = float(self.tk.call("tk", "scaling"))  # 工具列的字是照這個縮放排的（踩坑 34）
        self.title("截圖")
        self.overrideredirect(True)
        # 明講是小工具視窗，工作列才不會有按鈕（入口改放系統匣）。無框視窗本來也算，但每次截圖調透明度（-alpha）
        # Tk 會重設視窗樣式把這個標記洗掉，第一次截圖後工作列就冒出「截圖」按鈕（2026-12-08 實測，踩坑 76）
        self.attributes("-toolwindow", True)
        self.attributes("-topmost", True)
        self.configure(bg=self.BG, highlightthickness=1, highlightbackground=TOOLBAR_BORDER,
                       highlightcolor=TOOLBAR_BORDER)
        self.hide_on_capture = tk.BooleanVar(value=True)
        self.save_file = tk.BooleanVar(value=True)
        self.save_desktop = tk.BooleanVar(value=True)  # 截完桌面也放一份（董事長 2026-12-13）
        self.edit_next = False  # 這次框選完要不要開編輯視窗（只有選單「截圖後編輯」會設成 True）
        self.busy = False

        self._pinned = False
        self._pin_var = tk.BooleanVar(value=False)
        self._last_ai_mode = "白話解釋"
        self.ai_next = None
        self.ai_btn = None  # 這次是哪顆 AI 鈕按的（⏳ 顯示在它上面）；None 代表 ⚡
        self.rec_next = False
        self.reload_busy = False
        # 錄影狀態
        self.region_rec = RegionRecorder()  # 錄影（ffmpeg 畫面＋電腦聲音）
        self.rec_queue = queue.Queue()
        self.subtitle_queue = queue.Queue()  # 字幕做好的提示；不跟 rec_queue 共用，那邊會重設錄影按鈕狀態
        self._flashing = {}  # 正在閃提示的按鈕：{按鈕: (計時器, 原本的字)}
        self.auto_subtitle = tk.BooleanVar(value=True)
        self.rec_busy = False
        self.rec_since = None  # 開始錄影的時間；None 代表沒在錄

        font = ("Microsoft JhengHei UI", 11)
        self._build_buttons(font)
        self._bind_button_events()
        self._build_menu()
        self._start_background_work()

    def _build_buttons(self, font):
        """工具列上的按鈕：平常只看得到 ✂ 和 ▾，錄影秒數、截字和 AI 處理中的按鈕有事才出現"""
        # 兩排：上排 截圖／截字／翻譯，下排 白話／⚡／錄影；把手與 ▾ 跨兩排（董事長 2026-10-30，一排太長會超出螢幕）
        self.grip = tk.Label(self, text="⋮⋮", bg=self.BG, fg="#555", font=("Segoe UI", 10), cursor="fleur")
        self.grip.grid(row=0, column=0, padx=(6, 2), sticky="ns")
        self.body = tk.Frame(self, bg=self.BG)
        self.body.grid(row=0, column=1)
        self.btn = tk.Label(self.body, text="✂ 截圖", bg=self.BG, fg=self.FG, font=font, padx=8, pady=4, cursor="hand2")
        # 截字：框好就直接辨識文字並複製，不用先進編輯視窗再框一次
        self.ocr_btn = tk.Label(self.body, text="🔤 截字", bg=self.BG, fg=self.FG, font=font, padx=8, pady=4, cursor="hand2")
        # 翻譯、白話：框好直接送 AI，不用先按 ⚡ 再挑模式（董事長 2026-10-30）
        self.trans_btn = tk.Label(self.body, text=AI_BUTTON_TEXT["翻譯"], bg=self.BG, fg=self.FG, font=font, padx=8, pady=4, cursor="hand2")
        self.explain_btn = tk.Label(self.body, text=AI_BUTTON_TEXT["白話解釋"], bg=self.BG, fg=self.FG, font=font, padx=8, pady=4, cursor="hand2")
        self.quick_ai_btn = tk.Label(self.body, text="⚡", bg="#22c55e", fg="#ffffff",
                                     font=font, padx=8, pady=4, cursor="hand2")
        self.rec_btn = tk.Label(self.body, text="⏺ 錄影", bg=self.BG, fg=self.FG, font=font, padx=8, pady=4, cursor="hand2")
        for r, row in enumerate(TOOLBAR_ROWS):
            for col, name in enumerate(row):
                span = len(TOOLBAR_ROWS[0]) - len(row) + 1 if col == len(row) - 1 else 1  # 最後一顆補滿這一排
                getattr(self, name).grid(row=r, column=col, columnspan=span, sticky="ew", padx=1, pady=1)
        self._status_defaults = {}
        for i, name in enumerate(STATUS_BUTTONS):
            label = getattr(self, name)
            self._status_defaults[name] = label.cget("text")
            label.grid(row=len(TOOLBAR_ROWS) + i, column=0, sticky="ew", padx=1, pady=1)
            label.grid_remove()
        self.text_tools = self._build_text_tools(font)
        self.arrow = tk.Label(self, text="▾", bg=self.BG, fg=self.FG, font=font, padx=6, pady=4, cursor="hand2")
        self.arrow.grid(row=0, column=2, padx=(0, 4), sticky="ns")

    def _bind_button_events(self):
        """滑鼠移上去變色、左鍵／右鍵要做什麼、拖曳搬動、雙擊把手固定位置"""
        for w in (self.btn, self.ocr_btn, self.trans_btn, self.explain_btn, self.rec_btn, self.arrow):
            w.bind("<Enter>", lambda e, w=w: w.configure(bg=self.HOVER))
            w.bind("<Leave>", lambda e, w=w: w.configure(bg=self.BG))
        self.quick_ai_btn.bind("<Enter>", lambda e: self.quick_ai_btn.configure(bg="#16a34a"))
        # AI 處理中（⏳）滑鼠移出要維持深綠，不然會變成「亮綠底＋⏳」
        self.quick_ai_btn.bind("<Leave>", lambda e: self.quick_ai_btn.configure(
            bg="#16a34a" if self.quick_ai_btn.cget("text") == "⏳" else "#22c55e"))
        self.btn.bind("<Button-1>", lambda e: self.capture())
        self.ocr_btn.bind("<Button-1>", lambda e: self.capture(ocr=True))
        self.trans_btn.bind("<Button-1>", lambda e: self.capture_quick_ai("翻譯", self.trans_btn))
        self.explain_btn.bind("<Button-1>", lambda e: self.capture_quick_ai("白話解釋", self.explain_btn))
        self.quick_ai_btn.bind("<Button-1>", lambda e: self.capture_quick_ai())
        self.rec_btn.bind("<Button-1>", lambda e: self.record_button())
        # 右鍵：倒數 3 秒才截，先去打開會縮回去的選單（點工具列那一下選單就關了）
        self.btn.bind("<Button-3>", lambda e: self.capture_later())
        self.ocr_btn.bind("<Button-3>", lambda e: self.capture_later(ocr=True))
        self.arrow.bind("<Button-1>", self.show_menu)
        self.grip.bind("<Double-Button-1>", lambda e: self._toggle_pin())
        for w in (self.grip, self, self.body):
            w.bind("<ButtonPress-1>", self._drag_start)
            w.bind("<B1-Motion>", self._drag_move)

    def _build_menu(self):
        """按 ▾ 跳出的選單：截圖、錄影、工具、設定、工具列本身分組；快捷鍵放右邊那一欄（2026-12-02 整理，
        原本 19 項幾乎一長串沒分組，快捷鍵用全形空白塞在名稱後面對不齊）"""
        font = ("Microsoft JhengHei UI", 10)
        # 深色選單（2026-12-08，董事長：「更新 UI 一下」）：原本白底，跟深色工具列、Windows 深色模式不搭。
        # 用選項資料庫設，文字修正的子選單、之後新增的選單也一起變深色
        for key, value in MENU_COLORS.items():
            self.option_add(f"*Menu.{key}", value)
        m = self.menu = tk.Menu(self, tearoff=0, font=font)
        m.add_command(label="✂ 截圖", accelerator="Ctrl+Shift+S", command=self.capture)
        m.add_command(label="✏ 截圖後編輯（畫筆、AI 改圖）", command=lambda: self.capture(edit=True))
        m.add_command(label="🔤 截字（框選後直接複製文字）", command=lambda: self.capture(ocr=True))
        m.add_command(label="⏱ 3 秒後截圖（先打開選單）", accelerator="右鍵按 ✂", command=self.capture_later)
        m.add_command(label="🖥 全螢幕（遊戲用）", accelerator="Ctrl+Shift+A", command=self.capture_full)
        m.add_separator()
        m.add_command(label="⏺ 圈選範圍錄影（再按一次停止）", command=self.record_button)
        m.add_command(label="🎬 錄整個畫面／停止", accelerator="Ctrl+Shift+R", command=self.toggle_record)
        m.add_separator()
        m.add_command(label="🌐 讀網頁並摘要", command=self.read_webpage)
        if self.text_tools is not None:
            self.text_tools.add_menu_items(m)
        reload = tk.Menu(m, tearoff=0, font=font)
        reload.add_command(label="重開 Claude＋Codex", accelerator="Ctrl+Shift+F5", command=self.reload_ai)
        reload.add_command(label="只重開 Claude", command=lambda: self.reload_ai(("Claude",)))
        reload.add_command(label="只重開 Codex", command=lambda: self.reload_ai(("Codex",)))
        m.add_cascade(label="🔄 重開 Claude／Codex", menu=reload)
        m.add_separator()
        m.add_checkbutton(label="截圖時隱藏此工具列", variable=self.hide_on_capture)
        m.add_checkbutton(label="同時存成 PNG 檔", variable=self.save_file)
        m.add_checkbutton(label="同時存一份到桌面", variable=self.save_desktop)
        m.add_checkbutton(label="錄完自動加中文字幕", variable=self.auto_subtitle)
        m.add_command(label="📁 開啟截圖資料夾", command=self.open_folder)
        m.add_command(label="📁 開啟影片資料夾", command=lambda: os.startfile(VIDEO_DIR))
        m.add_separator()
        m.add_checkbutton(label="📌 固定位置", variable=self._pin_var, command=self._toggle_pin)
        m.add_command(label="✕ 結束", command=self._confirm_exit)

    def _start_background_work(self):
        """擺到主螢幕、定時檢查置頂和工作列、全域快捷鍵、錄影計時，以及救回上次沒收尾的錄影"""
        self._position_on_primary_monitor()
        self.after(1500, self._keep_topmost)
        self.after(1500, self._guard_taskbar)
        self.bind("<Configure>", self._on_moved, add="+")

        self.bind("<<Hotkey>>", lambda e: self.capture())
        self.bind("<<HotkeyFull>>", lambda e: self.capture_full())
        self.bind("<<HotkeyRec>>", lambda e: self.toggle_record())
        self.bind("<<HotkeyReload>>", lambda e: self.reload_ai())
        self.event_queue = queue.Queue()  # 背景執行緒要主執行緒做的事（Tk 事件名稱）
        self._poll_events()
        threading.Thread(target=self._hotkey_loop, daemon=True).start()
        self._start_tray()
        self.after(自動更新.FIRST_CHECK_MS, self._update_tick)
        self.after(300, self._rec_tick)
        leftovers = leftover_recordings()  # 這裡先拍下清單：等一下才開始的新錄影不會被當成沒收尾
        if leftovers:
            threading.Thread(target=self._recover_worker, name="工作中：救回錄影",
                             args=(leftovers, self.auto_subtitle.get()), daemon=True).start()

    def _poll_events(self):
        """背景執行緒（快捷鍵、系統匣）只放佇列，這裡每 50 毫秒拿出來變成 Tk 事件。
        讓它們自己呼叫 event_generate 的話：剛開時會丟例外、快捷鍵整組失效；關閉時會跟主執行緒互等（踩坑 82）"""
        try:
            while True:
                self.event_generate(self.event_queue.get_nowait(), when="tail")
        except queue.Empty:
            pass
        finally:
            self.after(50, self._poll_events)

    def _start_tray(self):
        """右下角系統匣的截圖圖示（董事長 2026-12-08）：左鍵截圖、右鍵小選單。圖示在自己的執行緒收訊息，
        選到的名稱放進佇列，由主執行緒來拿（跟全域快捷鍵同一招）；開不起來只記一行，工具列照常"""
        self.tray_queue = queue.Queue()
        self.bind("<<Tray>>", self._on_tray)

        def forward(name):
            self.tray_queue.put(name)
            self.event_queue.put("<<Tray>>")
        try:
            self.tray = TrayIcon(forward)
            if not self.tray.start():
                log("系統匣圖示沒開起來，這次只有浮動工具列")
        except Exception as ex:
            self.tray = None
            log(f"系統匣圖示沒開起來，這次只有浮動工具列：{ex!r}")

    def _on_tray(self, event=None):
        actions = {"capture": self.capture, "ocr": lambda: self.capture(ocr=True), "full": self.capture_full,
                   "record": self.record_button, "folder": self.open_folder, "exit": self._confirm_exit}
        while True:
            try:
                name = self.tray_queue.get_nowait()
            except queue.Empty:
                return
            if name in actions:
                actions[name]()

    # --- 自動更新（自動更新.py，2026-12-10）：別台發布新版本就在背景準備好，閒著時換檔重開 -----------------
    def _update_tick(self):
        """每 30 分鐘問一次 GitHub 公開版；開發這台（有 .git）、上一輪還在跑就跳過"""
        self.after(自動更新.CHECK_EVERY_MS, self._update_tick)
        if self.__dict__.get("_update_running") or 自動更新.is_dev_copy(HERE):
            return
        self._update_running = True
        result = queue.Queue()

        def work():  # 連網、下載、解壓都在背景，不卡工具列
            try:
                m = 自動更新.newer_release(HERE)
                result.put((m, 自動更新.prepare(m) if m else None, None))
            except Exception as ex:
                result.put((None, None, ex))
        threading.Thread(target=work, name="檢查更新", daemon=True).start()
        self._update_poll(result)

    def _update_poll(self, result):
        try:
            manifest, staged, error = result.get_nowait()
        except queue.Empty:
            self.after(1000, self._update_poll, result)
            return
        if error is not None:
            self._update_running = False
            log_once(self, "準備自動更新", error)  # 多半是沒網路，下一輪再試
            return
        if manifest is None:
            self._update_running = False
            return
        self._apply_update_when_idle(manifest, staged)

    def _update_idle(self):
        """沒在截圖、編輯、錄影、重開 AI，也沒有開著的視窗（對話、釘圖、文字結果）才換：重開會把它們關掉"""
        if self.busy or self.rec_busy or self.rec_since is not None or self.reload_busy:
            return False
        if any(t.name.startswith("工作中：") for t in threading.enumerate()):  # 字幕、救回錄影、讀網頁、看影片、潤稿
            return False
        widgets = [self]
        for w in widgets:  # 文字修正的視窗掛在更裡面，要一層一層往下找；縮到工作列的也算開著（踩坑 87）
            widgets += w.winfo_children()
        return not any(isinstance(w, tk.Toplevel) and w.state() != "withdrawn" for w in widgets)

    def _apply_update_when_idle(self, manifest, staged, sure=False):
        if not self._update_idle():
            self.after(60 * 1000, self._apply_update_when_idle, manifest, staged)
            return
        if not sure:  # 背景工作剛做完、結果視窗還沒開出來（最多 0.3 秒）看起來也是閒著：隔一秒再看一次
            self.after(1000, self._apply_update_when_idle, manifest, staged, True)
            return
        try:
            backup = 自動更新.apply_update(staged, HERE, manifest)
        except Exception as ex:
            self._update_running = False
            log(f"自動更新換檔沒成功，維持原本版本：{ex!r}")
            return
        finally:
            自動更新.discard(staged)
        log(f"自動更新：已換成 {manifest['版本']}（舊檔備份在 {backup}），重開工具列")
        self.withdraw()  # 先藏起來：新的看到舊視窗還在，會以為已經有一條在用就自己退出（踩坑 85）
        self.update_idletasks()
        try:
            自動更新.relaunch_toolbar(HERE)
        except Exception as ex:
            self.deiconify()
            self._update_running = False
            log(f"自動更新後重開工具列失敗，下次開機會用新版：{ex!r}")
            return
        self.destroy()

    def destroy(self):
        """關工具列時一起把系統匣圖示拿掉，不然右下角會留一個點了沒反應的空圖示"""
        tray = self.__dict__.get("tray")
        if tray is not None:
            self.tray = None
            try:
                tray.stop()
            except Exception as ex:
                log(f"系統匣圖示收不掉：{ex!r}")
        super().destroy()

    def _confirm_exit(self):
        """▾ 的「結束」緊鄰其他選項，容易點錯：先確認（2026-11-06 22:35 工具列就是從這條路被關掉的）"""
        if messagebox.askyesno("結束截圖工具", "確定要關掉截圖工具嗎？\n（5 分鐘內會自動再開起來）", parent=self):
            log("從選單按「結束」關掉工具列")
            self.destroy()

    def _build_text_tools(self, font):
        """文字修正併進這條工具列（董事長 2026-11-04：太多小工具在桌面跑）；它壞了也不能拖累截圖"""
        try:
            return load_text_tools().TextPanel(self.body, font)  # 全自動在背景跑，工具列不放按鈕
        except Exception as ex:
            log(f"文字工具載入失敗，這次只有截圖功能：{ex!r}")
            return None

    def _default_position(self):
        """工具列該擺的位置（x, y）；螢幕還沒準備好（開機剛登入時工作區是 0 或比工具列還小）回傳 None。
        2026-11-11 當機重開後一登入就啟動，工作區還沒好，算出 (0,0)，工具列跑到左上角像是不見了（踩坑 40）"""
        w, h = self.winfo_reqwidth(), self.winfo_reqheight()
        try:
            with open(TOOLBAR_POS_FILE, encoding="utf-8") as f:
                cfg = json.load(f)
            if cfg.get("pinned") and "x" in cfg and "y" in cfg:
                sw, sh = user32.GetSystemMetrics(0), user32.GetSystemMetrics(1)
                if sw < w or sh < h:
                    return None
                return max(0, min(int(cfg["x"]), sw - w)), max(0, min(int(cfg["y"]), sh - h))
        except (FileNotFoundError, KeyError, ValueError, OSError):
            pass
        # SPI_GETWORKAREA 回傳的是 Tkinter 相容的邏輯座標，避免 GetMonitorInfoW
        # 與 SetWindowPos 在 DPI 縮放環境下的座標系不一致（視窗落在工作列底下）。
        work = wintypes.RECT()
        user32.SystemParametersInfoW(0x0030, 0, ctypes.byref(work), 0)
        if work.right - work.left < w or work.bottom - work.top < h:
            return None
        return max(work.left, work.right - w - 40), max(work.top, work.bottom - h - 24)

    def _position_on_primary_monitor(self):
        self.update_idletasks()
        try:
            with open(TOOLBAR_POS_FILE, encoding="utf-8") as f:
                if json.load(f).get("pinned"):
                    self._pinned = True
                    self._pin_var.set(True)
                    self.grip.configure(text="📌", cursor="hand2")
        except (FileNotFoundError, ValueError, OSError):
            pass
        pos = self._default_position()
        self._auto_pos = pos or "等螢幕"  # 記住是工具自己擺的：之後螢幕好了、位置不對才會再擺（人拖過就不管）
        if pos is None:
            log("螢幕還沒準備好（工作區太小），工具列晚一點再擺")
            return
        self.geometry(f"+{pos[0]}+{pos[1]}")

    def _settle_position(self):
        """工具自己擺的位置後來發現不對（開機時螢幕還沒好），就照現在的螢幕再擺一次；人拖過就不動"""
        if self.__dict__.get("_pinned"):  # 不用 getattr：Tk 的 __getattr__ 在沒初始化的測試物件上會無限遞迴
            if not self.busy:
                self._return_to_pin()
            return
        auto = self.__dict__.get("_auto_pos")
        if auto is None or self.busy:
            return
        try:
            self.update_idletasks()
            now = (self.winfo_x(), self.winfo_y())
            if auto != "等螢幕" and now != auto:
                self._auto_pos = None  # 不是我們擺的位置了（人或 Windows 搬過）：交給 _ensure_on_primary
                return
            pos = self._default_position()
            if pos and pos != now:
                self.geometry(f"+{pos[0]}+{pos[1]}")
                self._auto_pos = pos
                log(f"工具列原本擺在 {now}，螢幕準備好後改擺到 {pos}")
        except Exception as ex:
            log_once(self, "擺放工具列", ex)

    def _return_to_pin(self):
        """固定時拖不動（_drag_start 擋掉），位置不對只可能是 Windows 搬的（關螢幕、開機、拔接螢幕）：一律擺回固定位置。
        舊做法把「位置跟自己擺的不一樣」當成人拖過就不管，開機後被搬到左上角 (0,0) 就一直留在那裡（踩坑 71）"""
        try:
            self.update_idletasks()
            now = (self.winfo_x(), self.winfo_y())
            pos = self._default_position()  # 固定位置，夾在現在的主螢幕內；螢幕還沒好回傳 None，等下一輪
            if pos is None or pos == now:
                return
            self.geometry(f"+{pos[0]}+{pos[1]}")
            self._auto_pos = pos
            if self.__dict__.get("_last_pin_fix") != (now, pos):  # Windows 不讓搬時每輪都會再試，同一個錯位置只記一次
                self._last_pin_fix = (now, pos)
                log(f"工具列被搬到 {now}（釘選在 {pos}），已擺回")
        except Exception as ex:
            log_once(self, "把固定的工具列擺回原位", ex)

    # 拖曳移動工具列
    def _drag_start(self, e):
        self._dx = None  # 固定時按下不算開始拖；連按兩下解除固定後手一抖，不能拿上次的位置來搬
        if not self._pinned:
            self._auto_pos = None  # 人自己擺的位置，之後不幫他搬
            self._dx, self._dy = e.x_root - self.winfo_x(), e.y_root - self.winfo_y()

    def _drag_move(self, e):
        if not self._pinned and self.__dict__.get("_dx") is not None:
            sw = user32.GetSystemMetrics(0)
            sh = user32.GetSystemMetrics(1)
            w = self.winfo_width()
            h = self.winfo_height()
            x = max(0, min(e.x_root - self._dx, sw - w))
            y = max(0, min(e.y_root - self._dy, sh - h))
            self.geometry(f"+{x}+{y}")

    def _keep_topmost(self):
        # 背景計時器只能補 -topmost，不能 lift()／focus_force()：董事長在別的程式打字時會被搶焦點
        try:
            if self.attributes("-alpha") < 0.5 and not self.busy:
                self.attributes("-alpha", 1)
            self.attributes("-topmost", True)
        except Exception:
            return
        self._check_layout()
        self.after(10000, self._keep_topmost)

    def _check_layout(self):
        """位置、縮放、大小、開機擺位一起檢查（每個都只在不對時才動）；被最小化時位置是 -32000，要先還原再查"""
        self._restore_if_minimized()
        self._ensure_on_primary()
        self._fix_dpi_scaling()
        self._restore_natural_size()
        self._settle_position()

    def _restore_if_minimized(self):
        """工具列沒有最小化按鈕，平常不會被縮小；11/15 晚上卻看到它被最小化（原因未明），像不見了。
        還原用 SW_SHOWNOACTIVATE，不用 deiconify：董事長在別的程式打字時不能被搶焦點。記一行好對照原因"""
        try:
            hwnd = int(self.wm_frame(), 16)
            if user32.IsIconic(hwnd):
                user32.ShowWindow(hwnd, SW_SHOWNOACTIVATE)
                log("工具列被最小化（原因未明），已還原")
        except Exception as ex:
            log_once(self, "檢查工具列有沒有被最小化", ex)  # 查不到就等下一輪，後面的位置檢查照做

    def _on_moved(self, e):
        """Windows 搬了工具列（鎖定／螢幕關掉再回來時搬到副螢幕、改大小）就接下來每秒檢查一次、連查 15 秒，
        不等 10 秒那輪（踩坑 53：11/12 五次，工具列在副螢幕或小號 3～11 秒）。喚醒那 1～2 秒系統回報的螢幕
        還不對，查錯了下一秒會再修回來，所以要連查，不能只查一次"""
        if e.widget is not self:
            return  # 綁在 toplevel 上，裡面的按鈕變大小也會進來
        now = (e.x, e.y, e.width, e.height)
        if now == self.__dict__.get("_last_geom"):
            return
        self._last_geom = now
        self._quick_until = time.monotonic() + QUICK_CHECK_SECONDS
        if not self.__dict__.get("_quick_running"):
            self._quick_running = True
            self.after(QUICK_CHECK_MS, self._quick_check)

    def _quick_check(self):
        try:
            if not self.busy:
                self._check_layout()
        except Exception as ex:
            log_once(self, "工具列快速檢查", ex)
        try:
            if time.monotonic() < self._quick_until:
                self.after(QUICK_CHECK_MS, self._quick_check)
                return
        except Exception as ex:
            log_once(self, "排下一次快速檢查", ex)
        self._quick_running = False

    def _guard_taskbar(self):
        """釘在工作列上時，切換程式（點工作列、Alt+Tab）Windows 會把工作列拉上來蓋住工具列，原本要等
        _keep_topmost 的 10 秒才回來，看起來像不見了（踩坑 52：11/12 六小時 38 次、每次 1～10 秒）。
        只在「真的被工作列本身蓋住」時重設置頂：開始功能表、通知、別的程式的視窗照樣在上面；不 lift、不搶焦點"""
        try:
            if not self.busy and taskbar_covers(int(self.wm_frame(), 16)):
                self.attributes("-topmost", True)
        except Exception as ex:
            log_once(self, "檢查工作列有沒有蓋住工具列", ex)  # 查不到就等下一輪，不能讓計時器斷掉
        try:
            self.after(TASKBAR_CHECK_MS, self._guard_taskbar)
        except tk.TclError:
            pass  # 視窗已經關了

    def _restore_natural_size(self):
        """螢幕休眠或切換時，Windows 搬工具列會連大小一起縮；Tk 把那個大小當成使用者指定的記住，
        字體改回來也不長回去，工具列只剩一小條（看起來像不見了）。放掉記住的大小就恢復"""
        if self.busy:
            return
        try:
            self.update_idletasks()
            have = (self.winfo_width(), self.winfo_height())
            want = (self.winfo_reqwidth(), self.winfo_reqheight())
            # 留 15% 緩衝：錄影計時、閃一下的提示會讓按鈕文字變寬，不能因此把工具列搬回預設位置
            if any(abs(h - w) / max(w, 1) > 0.15 for h, w in zip(have, want)):
                self.geometry("")
                self._position_on_primary_monitor()
                log(f"工具列大小 {have} 跟內容 {want} 不符，已恢復")
        except Exception as ex:
            log_once(self, "恢復工具列大小", ex)

    def _fix_dpi_scaling(self):
        """開機時螢幕縮放還沒套用好就啟動，字體會用錯的縮放，工具列縮成一小條；發現不對就照實際縮放重排。
        比的是「字體實際是照哪個縮放排的」（_font_scaling），不是 tk scaling：螢幕關掉再開時 Windows 發
        WM_DISPLAYCHANGE，Tk 會自己把 tk scaling 改回系統值，但已排好的字不跟著變（踩坑 34，2026-11-07 實測）。
        只看 tk scaling 會以為「已經對了」，工具列就一直卡在小號"""
        if self.busy:
            return
        try:
            # 先讓還沒生效的搬移套用：同一輪 _ensure_on_primary 剛把工具列從副螢幕搬回主螢幕時，geometry 要等
            # 閒置才真的搬，這時讀到的還是副螢幕 96 DPI，會把主螢幕上的字縮成小號、10 秒後才又放大
            # （11/08～11/11 重整紀錄 7 次「搬回主螢幕→縮放 3.00 跟螢幕 1.33 不符」，踩坑 41 實測）
            self.update_idletasks()
            want = user32.GetDpiForWindow(int(self.wm_frame(), 16)) / 72
            tk_now = float(self.tk.call("tk", "scaling"))
            have = getattr(self, "_font_scaling", None) or tk_now
            if want <= 0:
                return
            if abs(want - have) / want >= 0.15:
                rescale_widget_fonts(self, want)
                self._font_scaling = want  # 重排成功才記；中途出錯下次照樣再修
                self._position_on_primary_monitor()
                log(f"工具列字體縮放 {have:.2f} 跟螢幕 {want:.2f} 不符，已重排")
            elif abs(tk_now - have) / have >= 0.15:
                # 字是對的，只是 Tk 被螢幕變更改掉縮放：調回來，之後新開的視窗才不會變大或變小
                self.tk.call("tk", "scaling", have)
                log(f"Tk 縮放被螢幕變更改成 {tk_now:.2f}，已調回 {have:.2f}")
        except Exception as ex:
            log_once(self, "調整工具列字體縮放", ex)

    def _ensure_on_primary(self):
        """螢幕休眠或拔接時 Windows 會把工具列搬到副螢幕，主螢幕回來也不搬回；不在主螢幕就搬回來"""
        try:
            sw, sh = user32.GetSystemMetrics(0), user32.GetSystemMetrics(1)
            x, y = self.winfo_x(), self.winfo_y()
            w, h = self.winfo_width(), self.winfo_height()
            if not (0 <= x and x + w <= sw and 0 <= y and y + h <= sh):  # 整條都要在主螢幕內
                self._position_on_primary_monitor()
                log(f"工具列跑到主螢幕外（{x},{y}），已搬回主螢幕")
        except Exception as ex:
            log_once(self, "把工具列搬回主螢幕", ex)

    def _toggle_pin(self):
        # 按了釘選／取消釘選＝位置由人決定，之後不幫他搬。不清掉的話：釘選狀態開機（_auto_pos＝釘選位置），
        # 取消釘選後沒拖動，10 秒內 _settle_position 會照「沒釘選」的預設把它搬到右下角（Argon 審查 2026-11-11）
        self._auto_pos = None
        self._pinned = not self._pinned
        self._pin_var.set(self._pinned)
        if self._pinned:
            self.grip.configure(text="📌", cursor="hand2")
            self.update_idletasks()
            cfg = {"pinned": True, "x": self.winfo_x(), "y": self.winfo_y()}
            self.flash("📌 已固定", self.btn)
        else:
            self.grip.configure(text="⋮⋮", cursor="fleur")
            cfg = {"pinned": False}
            self.flash("⋮⋮ 已解除固定", self.btn)
        try:
            tmp = TOOLBAR_POS_FILE + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(cfg, f)
            os.replace(tmp, TOOLBAR_POS_FILE)
        except OSError:
            pass

    def show_menu(self, e):
        self.menu.tk_popup(self.arrow.winfo_rootx(), self.arrow.winfo_rooty() + self.arrow.winfo_height())

    # --- 錄影：ffmpeg 錄畫面＋電腦聲音（OBS 在這台電腦抓不到畫面，10/30 起不用） ---
    def record_button(self):
        """⏺ 錄影：沒在錄就先框選範圍、只錄那一塊；正在錄就停止（董事長 2026-10-30）"""
        if self.rec_busy:
            return
        if recording_now(self):
            self.toggle_record()
        else:
            self.capture(rec=True)

    def toggle_record(self):
        """Ctrl+Shift+R／選單：沒在錄就錄滑鼠所在的整個螢幕；正在錄（範圍或整個畫面）就停止"""
        if self.rec_busy:
            return
        if recording_now(self):
            self.rec_busy = True
            self.rec_btn.configure(text="⏳ 存檔中…", fg=self.FG)
            threading.Thread(target=self._stop_region_worker, daemon=True).start()
            return
        r = cursor_monitor_info().rcMonitor
        self._start_region_record((r.left, r.top, r.right, r.bottom), "全螢幕錄影")

    def _start_region_record(self, region, name="範圍錄影"):
        self.rec_busy = True
        self.rec_btn.configure(text="⏳ 準備錄影…", fg=self.FG)
        threading.Thread(target=self._region_worker, args=(region, name), daemon=True).start()

    def _region_worker(self, region, name="範圍錄影"):
        try:
            self.region_rec.start(region, name)
        except Exception as ex:
            if not isinstance(ex, RecordError):
                log(f"錄影啟動失敗：{ex!r}")
            quiet_beep(None)
            self.rec_queue.put(("error", f"✗ {ex}" if isinstance(ex, RecordError) else "✗ 錄影啟動失敗", None))
            return
        quiet_beep(880, 150)  # 嗶聲放外面：沒有音效裝置時不能讓「已經在錄」變成「啟動失敗」
        self.rec_queue.put(("started", None, None))

    def _stop_region_worker(self):
        try:
            path = self.region_rec.stop()
        except Exception as ex:
            log(f"錄影存檔失敗：{ex!r}")
            path = None
        quiet_beep(440, 350)
        self.rec_queue.put(("stopped", path, None))

    def _rec_tick(self):
        try:
            self._rec_tick_once()
            self._sync_status_buttons()
        finally:
            self.after(500, self._rec_tick)  # 出錯也要繼續看，否則錄影中斷了按鈕永遠不知道

    def _sync_status_buttons(self):
        """藏起來的按鈕，字跟平常不一樣（錄影秒數、處理中、提示）就顯示，回到平常就收起"""
        changed = False
        for name in STATUS_BUTTONS:
            label = getattr(self, name)
            active = label.cget("text") != self._status_defaults[name] or label in self._flashing
            if active != bool(label.grid_info()):
                (label.grid if active else label.grid_remove)()
                changed = True
        if changed:
            self.update_idletasks()
            self._ensure_on_primary()  # 變高可能超出螢幕下緣

    def _rec_tick_once(self):
        try:
            while True:
                kind, value, _ = self.rec_queue.get_nowait()
                self.rec_btn.configure(text="⏺ 錄影", fg=self.FG)
                if kind == "started":
                    self.rec_since = time.time()
                elif kind == "stopped":
                    self.rec_since = None
                    self.flash("✓ 已存影片" if value else "✗ 存檔失敗", self.rec_btn)
                    if value and self.auto_subtitle.get():
                        threading.Thread(target=self._subtitle_worker, name="工作中：字幕", args=(value,),
                                         daemon=True).start()
                elif kind == "error":
                    self.rec_since = None
                    self.flash(value, self.rec_btn)
                self.rec_busy = False
        except queue.Empty:
            pass
        try:
            self.flash(self.subtitle_queue.get_nowait(), self.rec_btn)
        except queue.Empty:
            pass
        if self.rec_since is not None and not self.rec_busy:
            s = int(time.time() - self.rec_since)
            self.rec_btn.configure(text=f"⏹ {s // 60:02d}:{s % 60:02d}", fg="#FF4D4D")
            self._check_stopped()
        elif not self.rec_busy and self.rec_btn not in self._flashing and self.rec_btn.cget("text") != "⏺ 錄影":
            self.rec_btn.configure(text="⏺ 錄影", fg=self.FG)  # 提示結束後把舊的錄影秒數寫回去時，要改回閒置

    def _subtitle_worker(self, video):
        try:
            self.subtitle_queue.put(make_subtitles(video))
        except Exception as ex:
            log(f"字幕失敗：{ex!r}")
            self.subtitle_queue.put("✗ 字幕失敗")

    def _recover_worker(self, stamps, with_subtitles):
        """啟動時救回上次沒收尾的錄影；開到一半不見的影片，等工具列回來就自動存好"""
        for stamp in stamps:
            try:
                path = recover_recording(stamp)
            except Exception as ex:
                log(f"救回錄影失敗：{ex!r}")
                continue
            if path:
                self.subtitle_queue.put("✓ 救回上次的錄影")
                if with_subtitles:
                    self._subtitle_worker(path)

    def _check_stopped(self):
        if self.rec_since is None or self.rec_busy:
            return
        if self.region_rec.proc is not None and not self.region_rec.is_recording():  # ffmpeg 自己結束了（例如螢幕設定變動）就收尾
            # 收尾要先佔住 rec_busy：不然合成到一半又按錄影，新錄影會蓋掉還在用的暫存檔
            self.rec_busy = True
            self.rec_btn.configure(text="⏳ 存檔中…", fg=self.FG)
            threading.Thread(target=self._stop_region_worker, daemon=True).start()

    # --- 重整 Claude / Codex ---
    def reload_ai(self, apps=("Codex", "Claude")):  # Claude 放最後，因為工具列可能是從它開出來的
        if self.reload_busy:
            return
        self.reload_busy = True
        self.arrow.configure(text="⏳")
        self.reload_queue = queue.Queue()
        threading.Thread(target=self._find_running_worker, args=(apps,), daemon=True).start()
        self.after(100, self._reload_poll)

    def _find_running_worker(self, apps):
        try:
            found = ("ask", [a for a in apps if app_running(a)])
        except Exception as ex:  # 一定要放結果進佇列，不然 reload_busy 永遠不會放下（踩坑 83）
            log(f"查不到 Claude／Codex 有沒有開著：{ex!r}")
            found = ("finish", [])
        self.reload_queue.put(found)

    def _restart_worker(self, names):
        done = []
        for name in names:
            try:
                restart_app(name)
                done.append(name)
                log(f"{name} 已重新啟動")
            except Exception as ex:
                log(f"{name} 重新啟動失敗：{ex!r}")
        self.reload_queue.put(("failed" if len(done) < len(names) else "finish",
                               [n for n in names if n not in done] or done))

    # 背景執行緒不能碰 tkinter，只把結果丟進佇列，由主執行緒輪詢處理
    def _reload_poll(self):
        try:
            kind, names = self.reload_queue.get_nowait()
        except queue.Empty:
            self.after(100, self._reload_poll)
            return
        if kind == "ask":
            chosen = []
            for name in names:
                self.lift()
                self.focus_force()
                if messagebox.askyesno(f"重新啟動 {name}", f"要把 {name} 完整關掉再重開嗎？\n{APPS[name]['warn']}",
                                       parent=self):
                    chosen.append(name)
            log(f"執行中：{names}，同意重開：{chosen}")
            if chosen:
                self.arrow.configure(text="⏳")
                threading.Thread(target=self._restart_worker, args=(chosen,), daemon=True).start()
                self.after(100, self._reload_poll)
                return
            names = []
        self.reload_busy = False
        self.arrow.configure(text="▾")
        if kind == "failed":
            self.flash("✗ " + "＋".join(names) + " 沒重開成功", self.btn)
        else:
            self.flash("✓ " + "＋".join(names) if names else "✗ 沒有重開", self.btn)

    def open_folder(self):
        os.makedirs(SAVE_DIR, exist_ok=True)
        os.startfile(SAVE_DIR)

    def read_webpage(self):
        url = simpledialog.askstring("讀網頁並摘要", "貼上網址：", parent=self)
        if not url or not url.strip():
            return
        url = url.strip()
        if not url.startswith(("http://", "https://")):
            url = "https://" + url
        key = claude_ai.load_api_key()
        result = {}

        def work():
            try:
                text = fetch_url_text(url)
                if not text.strip():  # 不然 rewrite_text 會說「剪貼簿是空的」，跟網頁無關（踩坑 51）
                    result.update(failed=True, out="（這個網頁抓不到文字：內容可能要開瀏覽器跑程式才看得到）")
                    return
                result["out"] = claude_ai.rewrite_text(
                    "摘要", text, key,
                    modes=claude_ai.text_modes())
            except claude_ai.AIError as e:
                result.update(failed=True, out=f"（AI 摘要失敗：{e}）")
            except Exception as e:
                result.update(failed=True, out=f"（抓取失敗：{e}）")

        def poll():
            if "out" not in result:
                self.after(200, poll)
                return
            TextWindow(self, result["out"], failed=result.get("failed", False))

        threading.Thread(target=work, name="工作中：讀網頁", daemon=True).start()
        self.after(200, poll)

    def _hotkey_loop(self):
        # 快捷鍵若已被別的程式佔用就註冊失敗，那組只能改用按鈕／選單
        register_hotkeys()
        names = {HOTKEY_ID: "<<Hotkey>>", HOTKEY_FULL_ID: "<<HotkeyFull>>", HOTKEY_REC_ID: "<<HotkeyRec>>",
                 HOTKEY_RELOAD_ID: "<<HotkeyReload>>"}
        msg = wintypes.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:  # 0＝結束、-1＝出錯
            if msg.message == 0x0312 and msg.wParam in names:  # WM_HOTKEY
                self.event_queue.put(names[msg.wParam])

    def _show_open_editor(self):
        """編輯視窗沒關（常見是縮到工作列）時工具列在等它，按鈕會像壞掉；使用者按下去就把它叫回前面"""
        editor = getattr(self, "_editor", None)
        if editor is None:
            return
        try:
            if not editor.winfo_exists():
                return
            editor.deiconify()
            editor.lift()
            editor._bring_to_foreground()
        except tk.TclError:
            return
        if not getattr(self, "_editor_noticed", False):  # flash 會把當下文字當原字，連按時不能疊
            self._editor_noticed = True
            self.flash("✏ 編輯中…")
            self.after(1600, lambda: setattr(self, "_editor_noticed", False))

    def capture(self, ocr=False, edit=False, rec=False):
        if self.busy:
            self._show_open_editor()
            return
        self.busy = True
        self.confirm_next = not (ocr or edit or rec)  # 只有單純截圖才跳 LINE 那排工具；截字、錄影框完直接做
        self.ocr_next = ocr    # True：框選完直接辨識文字，不進編輯畫面
        self.edit_next = edit  # True：框選完開編輯視窗；預設直接複製圖片
        self.rec_next = rec    # True：框選完只錄那個範圍（不複製、不存圖）
        if self.hide_on_capture.get():
            self.attributes("-alpha", 0)
            self.after(250, self._open_selector)
        else:
            self._open_selector()

    def capture_later(self, seconds=3, ocr=False):
        """倒數幾秒才凍結畫面：選單、下拉清單一被點到別處就會縮回去，先按這個再去打開它"""
        if self.busy:
            self._show_open_editor()
            return
        self.busy = True
        btn, text = (self.ocr_btn, "🔤 截字") if ocr else (self.btn, "✂ 截圖")
        self._count_down(seconds, btn, text, ocr)

    def _count_down(self, left, btn, text, ocr):
        if left > 0:
            btn.configure(text=f"⏱ {left}…")
            self.after(1000, self._count_down, left - 1, btn, text, ocr)
            return
        btn.configure(text=text)
        self.busy = False
        self.capture(ocr=ocr)

    def capture_quick_ai(self, mode=None, label=None):
        """框選後直接送 AI 分析，跳過編輯器；沒指定模式（⚡）就用上次的 AI 模式"""
        if self.busy:
            self._show_open_editor()
            return
        self.busy = True
        self.confirm_next = False
        self.ai_next = mode or self._last_ai_mode
        self.ai_btn = label or self.quick_ai_btn  # 處理中的 ⏳ 顯示在按下的那顆按鈕上
        self.ocr_next = False
        self.edit_next = False
        if self.hide_on_capture.get():
            self.attributes("-alpha", 0)
            self.after(250, self._open_selector)
        else:
            self._open_selector()

    def _open_selector(self):
        try:
            self._selector = Selector(self, self.done)  # 留著，範圍錄影要讀它框的位置
        except Exception:
            self.done(None)
            self.flash("✗ 擷取失敗，請重試")

    def capture_full(self):
        if self.busy:
            self._show_open_editor()
            return
        self.busy = True
        self.attributes("-alpha", 0)
        self.after(300, self._grab_full)

    def _grab_full(self):
        try:
            img = grab_cursor_monitor()
            if self._store_capture(img, self.save_file.get(), self.btn, desktop=self.save_desktop.get()):
                try:
                    winsound.MessageBeep(winsound.MB_OK)
                except RuntimeError:
                    pass  # 沒有音效裝置：圖已經截好了，不能說成擷取失敗
        except Exception:
            self.flash("✗ 擷取失敗，請重試", self.btn)
        finally:
            self.attributes("-alpha", 1)
            self.attributes("-topmost", True)
            self.busy = False

    def done(self, img):
        self.attributes("-alpha", 1)
        self.attributes("-topmost", True)
        # 這次框選的用途一進來就取出並清掉，取消框選（img 是 None）也不會殘留到下一次
        ocr, ai_mode, edit = getattr(self, "ocr_next", False), getattr(self, "ai_next", None), getattr(self, "edit_next", False)
        ai_btn, rec = getattr(self, "ai_btn", None), getattr(self, "rec_next", False)
        copy_only = getattr(self, "copy_only_next", False)
        show_text, self.ocr_show_next = getattr(self, "ocr_show_next", False), False
        tool, self.edit_tool_next = getattr(self, "edit_tool_next", None), None
        self.ocr_next, self.ai_next, self.edit_next, self.ai_btn, self.rec_next = False, None, False, None, False
        self.copy_only_next = False
        pin, self.pin_next = self.__dict__.get("pin_next", False), False
        # 用完就放掉遮罩：它留著一整張全螢幕截圖和畫面圖層，約佔 50 MB 以上
        selector, self._selector = getattr(self, "_selector", None), None
        if img is not None and rec:
            self.busy = False  # 錄影期間工具列照樣能截圖
            # LINE 工具排的 ⏺ 在錄影中也按得到：再開一次會把正在錄的那支蓋掉、存不起來（踩坑 33）
            if self.rec_busy or recording_now(self):
                self.flash("⏺ 已經在錄，先按 ⏹ 停止", self.rec_btn)
                return
            self._start_region_record(selector.region)
            return
        if img is not None and copy_only:  # LINE 那排的「複製」：只放剪貼簿，不存檔
            self.busy = False
            self._store_capture(img, False)
            return
        if img is not None and pin:
            self.busy = False  # 釘圖留在畫面上時工具列照樣能截圖
            self._pin_image(img, selector)
            return
        if img is not None and ocr and show_text:
            def show_window(text):
                self.busy = False
                self._show_ocr_text(text)

            run_ocr_async(self, img, show_window)  # 不顯示藏起來的進度鈕：約 1 秒就跳結果，工具列也不會被撐高跳位
            return
        if img is not None and ocr:
            self.ocr_btn.configure(text="⏳ 辨識中…")

            def show(text):
                self.ocr_btn.configure(text="🔤 截字")
                self.busy = False
                self._copy_ocr_text(text)

            run_ocr_async(self, img, show)
            return
        if img is not None and ai_mode:
            self._run_quick_ai(img, ai_mode, ai_btn)
            return
        if img is not None and edit:
            try:
                self._editor = Editor(self, img, self._finish_capture)  # 編輯完才複製；編輯期間 busy 保持 True
                if tool:
                    self._editor.set_tool(tool)
            except Exception as ex:  # 開不起來要放開 busy，否則整條工具列按不動；圖片照樣複製，不白截
                log(f"編輯視窗開不起來：{ex!r}")
                self._finish_capture(img)
            return
        self._finish_capture(img)

    def _pin_image(self, img, selector):
        """框完的「📌 釘圖」：擺回原本截的位置；不自動複製、不存檔，右鍵選單才複製"""
        region = getattr(selector, "region", None)
        pos = region[:2] if region else (self.winfo_pointerx(), self.winfo_pointery())
        try:
            PinWindow(self, img, pos, copy=lambda im: self._store_capture(im, False), save_dir=SAVE_DIR)
        except Exception as ex:  # 開不起來就照「複製」處理，不白截
            log(f"釘圖開不起來：{ex!r}")
            self._store_capture(img, False)

    def _run_quick_ai(self, img, mode, btn=None):
        """框選完直接送 AI 分析，不開編輯畫面"""
        btn = btn or self.quick_ai_btn
        if btn is self.quick_ai_btn:
            busy_look, idle_look = {"bg": "#16a34a", "text": "⏳"}, {"bg": "#22c55e", "text": "⚡"}
        else:  # 原字用固定表，不用 cget：按鈕正在閃提示時會讀到暫時的字
            busy_look, idle_look = {"text": "⏳ AI 處理中…"}, {"text": AI_BUTTON_TEXT[mode]}
        btn.configure(**busy_look)
        result = {}

        def work():
            # 轉圖、讀金鑰也放進來：在畫面執行緒出錯的話 busy 永遠不會放開，整條工具列按不動
            try:
                result["png"] = image_to_ai_png(img)
                result["text"] = claude_ai.describe_image(mode, result["png"], claude_ai.load_api_key())
            except claude_ai.AIError as ex:
                result.update(failed=True, text=f"（AI {mode}失敗：{ex}）")
            except Exception:
                result.update(failed=True, text="（AI 失敗：發生未預期的錯誤）")

        def poll():
            if "text" not in result:
                self.after(200, poll)
                return
            btn.configure(**idle_look)
            self.busy = False
            self._last_ai_mode = mode
            failed = result.get("failed", False)
            if mode == "白話解釋" and not failed:
                ChatWindow(self, result["png"], result["text"])
            else:
                TextWindow(self, result["text"], failed=failed)

        threading.Thread(target=work, daemon=True).start()
        self.after(200, poll)

    def _copy_ocr_text(self, text):
        """截字（▾ 選單）：辨識結果直接放進剪貼簿，只在按鈕上閃一下結果，不跳視窗（董事長 2026-10-30）"""
        text = (text or "").strip()
        if not text or text.startswith(OCR_FAIL_PREFIX):  # 沒辨識到字或辨識失敗
            self.flash("✗ 沒辨識到文字" if not text else "✗ 辨識失敗", self.ocr_btn)
            return
        if clipboard_win.set_text(text):
            self.flash(f"✓ 已複製 {len(text)} 字", self.ocr_btn)
        else:
            self.flash("✗ 剪貼簿忙碌，請再試", self.ocr_btn)

    def _show_ocr_text(self, text):
        """框完工具排的「文字」：仿 LINE，把擷取到的字顯示出來並複製好（董事長 2026-11-04）"""
        text = (text or "").strip()
        if text.startswith(OCR_FAIL_PREFIX):
            log(f"文字辨識失敗：{text[:200]}")
            TextWindow(self, text, copied=False)
        elif not text:
            TextWindow(self, "（沒有辨識到文字）", copied=False)
        else:
            TextWindow(self, text, copied=clipboard_win.set_text(text))

    def _finish_capture(self, img):
        self.busy = False
        self._editor = None
        if img is None:
            return
        self._store_capture(img, self.save_file.get(), desktop=self.save_desktop.get())

    def _store_capture(self, img, save_file, label=None, desktop=False):
        """放進剪貼簿；save_file＝存到「圖片\\截圖」，desktop＝桌面也放一份。其中一份存不成，不影響其他的"""
        try:
            copied = copy_image_to_clipboard(img, self.winfo_id())
        except Exception:
            copied = False
        path, failed = None, []
        if save_file:
            try:
                path = save_capture_image(img)
            except OSError as ex:
                failed.append("截圖資料夾")
                log(f"截圖存檔失敗（截圖資料夾）：{ex!r}")
        saved = path is not None
        if desktop:
            try:
                folder = 螢幕視窗.desktop_folder()
                if path:  # 直接複製剛存好的檔，大圖不用再壓一次
                    shutil.copyfile(path, os.path.join(folder, os.path.basename(path)))
                else:
                    save_capture_image(img, folder)
                saved = True
            except OSError as ex:
                failed.append("桌面")
                log(f"截圖存檔失敗（桌面）：{ex!r}")
        if failed and saved:
            text = f"{'✓ 已複製' if copied else '✗ 複製失敗'}，{failed[0]}沒存到"
        elif failed:
            text = "✓ 已複製，存檔失敗" if copied else "✗ 複製及存檔失敗"
        elif copied:
            text = "✓ 已複製並存檔" if saved else "✓ 已複製"
        else:
            text = "✓ 已存檔，複製失敗" if saved else "✗ 複製失敗，剪貼簿忙碌"
        self.flash(text, label)
        return copied or saved

    def flash(self, text, label=None):
        label = label or self.btn
        pending = self._flashing.pop(label, None)
        if pending:  # 上一個提示還沒結束：沿用真正的原字，否則按鈕會永遠停在提示文字
            self.after_cancel(pending[0])
        original = pending[1] if pending else label.cget("text")
        label.configure(text=text, fg="#06C755")

        def restore():
            self._flashing.pop(label, None)
            label.configure(text=original, fg=self.FG)
        self._flashing[label] = (self.after(1500, restore), original)


def already_running(name="截圖工具列_單一執行"):
    """同時開兩支會疊在一起，後開的那支快捷鍵也註冊不到；用具名互斥鎖判斷，程序結束時系統會自動放開"""
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateMutexW.argtypes = [wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR]
    kernel.CreateMutexW.restype = wintypes.HANDLE
    kernel.CreateMutexW(None, False, name)
    return ctypes.get_last_error() == 183  # ERROR_ALREADY_EXISTS


def toolbar_window_alive(find=None) -> bool:
    """真的有一條工具列開著（看得到視窗），不是只剩一支正在收尾的程式"""
    user = ctypes.WinDLL("user32")
    user.FindWindowW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR]
    user.FindWindowW.restype = wintypes.HWND
    user.IsWindowVisible.argtypes = [wintypes.HWND]
    hwnd = find() if find else user.FindWindowW("TkTopLevel", "截圖")
    return bool(hwnd) and bool(user.IsWindowVisible(hwnd))


def claim_single_instance(name="截圖工具列_單一執行", timeout=60, mutex_exists=None, window_alive=toolbar_window_alive,
                          sleep=time.sleep, clock=time.monotonic):
    """回傳（結果, 等了幾秒）：ok＝可以開；running＝已經有一條在用；timeout＝舊的一直沒結束。
    2026-11-06 22:36 排程去開工具列卻沒開成：舊的可能還在收尾，新的一看「已經有了」就直接退出，又沒留紀錄。
    所以看到互斥鎖還在、卻看不到工具列視窗時，先等舊的結束，不馬上放棄"""
    mutex_exists = mutex_exists or (lambda: already_running(name))
    started = clock()
    while True:
        if not mutex_exists():
            return "ok", clock() - started
        if window_alive():
            return "running", clock() - started
        if clock() - started > timeout:
            return "timeout", clock() - started
        sleep(1)


def _mutex_probe(name="截圖工具列_單一執行"):
    """看鎖還在不在；沒人用就留著當自己的鎖，有人用就把剛拿到的代號關掉，不讓舊的鎖因為我們一直存在"""
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateMutexW.argtypes = [wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR]
    kernel.CreateMutexW.restype = wintypes.HANDLE
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    handle = kernel.CreateMutexW(None, False, name)
    if ctypes.get_last_error() == 183:  # ERROR_ALREADY_EXISTS
        kernel.CloseHandle(handle)
        return True
    return False


def main():
    """開工具列：截圖.pyw（雙擊、排程、launch_tool 開的那支）只呼叫這裡"""
    result, waited = claim_single_instance(mutex_exists=_mutex_probe)
    if result == "timeout":
        log(f"舊的截圖工具列 {int(waited)} 秒都沒結束，這次沒開，下一次排程再試")
    elif result == "ok":
        if waited >= 1:
            log(f"等舊的截圖工具列結束才開（等了 {int(waited)} 秒）")
        ensure_dict_file()
        app = Toolbar()
        黑盒子.install("截圖", app)
        app.mainloop()


if __name__ == "__main__":
    main()
