"""文字修正工具（Windows）

解決微軟注音 / 語音輸入選錯同音字的問題：
- 【自動監控模式】：你 Ctrl+C 複製任何文字後，工具自動偵測錯字並修正剪貼簿。
  再按 Ctrl+V 貼上時就已經是正確的文字了。
- 【手動模式】快捷鍵 Ctrl+Shift+C：顯示修正視窗，逐一確認每處修正。
- 可從介面新增自己常打錯的詞，存回 修正詞庫.json
- 【✨ AI】複製文字後按工具列的 AI，選潤稿／改錯字／翻譯或自訂範本，結果直接放回剪貼簿，按 Ctrl+V 貼上。
  呼叫 Claude 的部分在 claude_ai.py（和截圖工具共用）；自訂範本放 AI範本.json。
"""
import ctypes
import json
import os
import queue
import re
import sys
import threading
import time
import tkinter as tk
from tkinter import messagebox
from ctypes import wintypes

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "lib"))
sys.path.insert(0, HERE)
import claude_ai  # noqa: E402
import clipboard_win  # noqa: E402  不用 Tk 剪貼簿：在這台電腦 clipboard_clear 會當掉
import inplace_polish  # noqa: E402  打完字按快捷鍵，原地換成 AI 處理過的文字
import yt_digest  # noqa: E402  複製 YouTube 網址 → Gemini 看影片 → 白話重點
import keys_win  # noqa: E402  剪貼簿序號
import 打字校對  # noqa: E402  分辨詞庫裡哪些詞看到就能改
import 打字監看  # noqa: E402  打字時看前後文自動改錯字
import 錯字學習  # noqa: E402  自動記錄打錯的字，通過把關就補進詞庫
from 螢幕視窗 import after_if_alive, dark_title_bar_soon, dont_steal_focus  # noqa: E402

DICT_FILE = os.path.join(HERE, "修正詞庫.json")
MOD_ALT, MOD_CONTROL, MOD_NOREPEAT = 0x0001, 0x0002, 0x4000
# 原地處理（董事長 2026-10-25：打完字、還沒送出就潤稿）：Ctrl+Alt+字母
INPLACE_HOTKEYS = {11: (0x52, "潤稿"), 12: (0x45, "改錯字"), 13: (0x46, "改寫正式")}  # R、E、F

user32 = ctypes.windll.user32


def screen_size():
    """Windows 當下的主螢幕寬高（Tk 的螢幕寬高是啟動時記下的，開機縮放還沒套用時會算錯）"""
    return user32.GetSystemMetrics(0), user32.GetSystemMetrics(1)


# --- 詞庫管理 --------------------------------------------------------------

def load_dict() -> dict:
    return try_load_dict() or {}


def try_load_dict() -> dict | None:
    """讀詞庫；讀不到或格式壞了回傳 None（跟「詞庫是空的」分開，呼叫端才知道要不要沿用舊的）"""
    try:
        with open(DICT_FILE, encoding="utf-8-sig") as f:
            data = json.load(f)
        return {k: v for k, v in data.items()
                if not k.startswith("_") and isinstance(v, str)}
    except Exception:
        return None


def save_dict(rules: dict, original: dict | None = None):
    """存詞庫；成功回傳實際存進去的詞（dict，可能是空的），失敗回傳 None。
    給 original（開視窗那一刻的詞庫）時只套用「這次改過的地方」：視窗開著的期間錯字學習可能在背景補了新詞，
    原本拿開視窗時抄下的舊內容整份蓋回去，那些新詞就不見了（2026-11-11 審查找到，踩坑 43）"""
    with 錯字學習.DICT_LOCK:  # 讀舊的到寫回去之間，錯字學習不能插進來加詞
        return _save_dict_locked(rules, original)


def _save_dict_locked(rules, original):
    try:
        existing = {}
        try:
            with open(DICT_FILE, encoding="utf-8-sig") as f:
                existing = json.load(f)
        except FileNotFoundError:
            pass  # 新檔案，允許從空白開始
        except Exception:
            return None  # 檔案存在但讀不了：不覆寫，保護現有資料
        meta = {k: v for k, v in existing.items() if k.startswith("_")}
        if original is not None:
            merged = {k: v for k, v in existing.items() if not k.startswith("_")}
            for k in original:
                if k not in rules:
                    merged.pop(k, None)   # 這次刪掉的
            for k, v in rules.items():
                if original.get(k) != v:
                    merged[k] = v         # 這次新增或改過的
            rules = merged
        payload = json.dumps({**meta, **rules}, ensure_ascii=False, indent=2)
        # 暫存檔名要跟錯字學習（同一支程式的另一條執行緒）錯開，兩邊同時寫才不會互相蓋掉暫存檔
        tmp = f"{DICT_FILE}.{os.getpid()}_{threading.get_ident()}.tmp"
        with open(tmp, "w", encoding="utf-8-sig") as f:
            f.write(payload)
        os.replace(tmp, DICT_FILE)
        return rules
    except Exception:
        return None


def scaled(widget, pixels: int) -> int:
    """視窗大小跟著螢幕縮放：併進截圖工具列後程式會感知高縮放，字變大，固定像素的視窗會塞不下"""
    return int(pixels * float(widget.tk.call("tk", "scaling")) / 1.333)


# --- 修正核心 --------------------------------------------------------------

def copy_final_text(text: str, watcher=None) -> bool:
    """使用者確認過的文字：放進剪貼簿，但不要再被自動修正改掉（例如他特地略過的字）。
    watcher＝正在看剪貼簿的那個 ClipboardWatcher，由呼叫的人交進來（2026-11-15 不再放全域變數）"""
    if watcher is not None:
        watcher.leave_alone(text)
    return clipboard_win.set_text(text)


def typing_fix_message(pairs) -> str:
    shown = "、".join(f"{wrong}→{right}" for wrong, right in pairs[:3])
    more = f" 等 {len(pairs)} 處" if len(pairs) > 3 else ""
    return f"✓ 已改：{shown}{more}（Ctrl+Z 復原）"


def find_corrections(text: str, rules: dict, words=None) -> list:
    """回傳 [(起始, 結束, 原文, 建議), ...] 按位置排序、不重疊。
    words＝詞表：換了會拆壞旁邊常用詞的就不改（「所以經過」不能變「所已經過」，踩坑 80）"""
    hits = []
    for wrong, correct in rules.items():
        if wrong == correct:
            continue
        for m in re.finditer(re.escape(wrong), text):
            if len(wrong) == len(correct) and 打字校對.breaks_real_word(text, m.start(), correct, words):
                continue
            hits.append((m.start(), m.end(), wrong, correct))
    hits.sort(key=lambda x: (x[0], -(x[1] - x[0])))
    merged, last_end = [], -1
    for h in hits:
        if h[0] >= last_end:
            merged.append(h)
            last_end = h[1]
    return merged


def apply_all(text: str, corrections: list) -> str:
    result, prev = [], 0
    for start, end, _, correct in corrections:
        result.append(text[prev:start])
        result.append(correct)
        prev = end
    result.append(text[prev:])
    return "".join(result)


# --- 自動監控：剪貼簿監控執行緒 -------------------------------------------

class ClipboardWatcher:
    """背景執行緒：每 0.4 秒看剪貼簿有沒有變，有新文字就修正後放回去"""

    def leave_alone(self, text):
        """這段字是使用者確認過、自己要複製的：下一輪看到它不要再修"""
        self._last = text

    def __init__(self, get_rules, on_corrected, on_error, get_seq=keys_win.clipboard_sequence, get_words=lambda: None):
        self._get_rules = get_rules
        self._get_words = get_words   # 詞表：會拆壞常用詞的不改
        self._on_corrected = on_corrected   # callback(原文, 修正後, 修正數)
        self._on_error = on_error
        self._get_seq = get_seq
        self._seq = None
        self._last = None
        self.paused = False   # 原地潤稿抓字、貼回時暫停，免得自動修正插手
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, daemon=True)

    def start(self):
        if self._thread.is_alive():  # 剛按關又馬上按開：舊的還沒停，不能再 start 一次，否則會出錯、開關顯示不對
            if not self._stop.is_set():
                return
            self._thread.join(timeout=2)
        self._stop.clear()
        self._seq = self._get_seq()  # 開啟前就在剪貼簿裡的東西不是使用者現在複製的，不要去改
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def stop(self):
        self._stop.set()

    def resume(self):
        """原地潤稿做完：現在剪貼簿的內容不要再被自動修正改"""
        self._seq = self._get_seq()  # 先記序號再讀內容：中間有人複製新的，下一輪還看得到
        self._last = self._read_clipboard()
        self.paused = False

    def _changed(self) -> bool:
        """先看序號：不必每 0.4 秒打開剪貼簿，否則會害別的程式複製失敗（同一時間只能一個程式開）"""
        seq = self._get_seq()
        if seq == self._seq:
            return False
        self._seq = seq
        return True

    def _read_clipboard(self) -> str | None:
        return clipboard_win.get_text()

    def _write_clipboard(self, text: str) -> bool:
        return clipboard_win.set_text(text)

    def _run(self):
        while not self._stop.is_set():
            if self.paused:
                time.sleep(0.2)
                continue
            try:
                if self._changed():
                    text = self._read_clipboard()
                    if text and text != self._last and text.strip():
                        self._last = text
                        rules = self._get_rules()
                        corrections = find_corrections(text, rules, self._get_words())
                        if corrections:
                            fixed = apply_all(text, corrections)
                            if self._write_clipboard(fixed):
                                self._last = fixed  # 避免下一輪重複偵測
                                self._on_corrected(text, fixed, len(corrections))
            except Exception as ex:
                self._on_error(str(ex))
            time.sleep(0.4)


# --- 修正視窗（手動模式）---------------------------------------------------

def parse_dict_lines(text: str) -> tuple:
    """回傳（詞庫, 看不懂的行）"""
    rules, bad = {}, []
    for line in text.splitlines():
        if not line.strip():
            continue
        parts = line.split("\t", 1)
        wrong, correct = (parts[0].strip(), parts[1].strip()) if len(parts) == 2 else ("", "")
        if wrong and correct:
            rules[wrong] = correct
        else:
            bad.append(line.strip())
    return rules, bad


class DictEditor(tk.Toplevel):
    BG, FG = "#2b2b2b", "#e6e6e6"
    FONT = ("Microsoft JhengHei UI", 11)
    FONT_S = ("Microsoft JhengHei UI", 10)

    def __init__(self, master, rules: dict, on_save=None):
        super().__init__(master)
        self.title("管理修正詞庫")
        self.configure(bg=self.BG)
        self.attributes("-topmost", True)
        self.on_save = on_save
        self.rules = dict(rules)

        tk.Label(self, text="左欄：打錯的詞　右欄：正確的寫法　（每行一組，用 Tab 分隔）",
                 bg=self.BG, fg="#aaa", font=self.FONT_S).pack(padx=10, pady=(8, 2))

        self.box = tk.Text(self, font=self.FONT, bg="#1e1e1e", fg=self.FG,
                           insertbackground=self.FG, width=50, height=20,
                           relief="flat", padx=8, pady=8)
        self.box.pack(fill="both", expand=True, padx=10, pady=4)
        for wrong, correct in self.rules.items():
            self.box.insert("end", f"{wrong}\t{correct}\n")

        bar = tk.Frame(self, bg=self.BG)
        bar.pack(fill="x", padx=10, pady=(0, 10))
        for text, cmd in [("💾 儲存", self._save), ("關閉", self.destroy)]:
            b = tk.Label(bar, text=text, bg=self.BG, fg=self.FG, font=self.FONT,
                         padx=7, pady=3, cursor="hand2")
            b.pack(side="left" if text == "💾 儲存" else "right")
            b.bind("<Button-1>", lambda e, c=cmd: c())

        self.update_idletasks()
        sw, sh = screen_size()
        w, h = min(scaled(self, 500), sw - 80), min(scaled(self, 460), sh - 120)
        self.geometry(f"{w}x{h}+{(sw - w) // 2}+{(sh - h) // 2}")
        dark_title_bar_soon(self)  # 跟系統深色模式、深色畫面一致（2026-12-02）

    def _save(self):
        new_rules, bad = parse_dict_lines(self.box.get("1.0", "end"))
        if bad:  # 舊版默默丟掉：用空白隔開的那幾條就被刪了
            messagebox.showerror("還不能儲存", f"這一行沒有用 Tab 分開左右兩欄：\n{bad[0]}", parent=self)
            return
        if self.rules and not new_rules and not messagebox.askyesno("清空詞庫？", "這樣會刪掉全部詞語，確定嗎？", parent=self):
            return
        saved = save_dict(new_rules, original=self.rules)  # 只套用這次在視窗裡改的地方
        if saved is not None:
            if self.on_save:
                self.on_save(saved)
            self.destroy()
        else:
            messagebox.showerror("錯誤", "儲存失敗", parent=self)


# --- 結果視窗（YouTube 重點等長文字）---------------------------------------

class ResultWindow(tk.Toplevel):
    BG, FG = "#2b2b2b", "#e6e6e6"
    FONT = ("Microsoft JhengHei UI", 12)
    FONT_S = ("Microsoft JhengHei UI", 10)

    def __init__(self, master, title: str, text: str, saved_path: str | None = None, watcher=None):
        super().__init__(master)
        self._watcher = watcher  # 複製時告訴它別再改這段字
        self.title(title)
        self.configure(bg=self.BG)
        self.attributes("-topmost", True)
        self.text = text
        box = tk.Text(self, wrap="word", font=self.FONT, bg="#1e1e1e", fg=self.FG, relief="flat",
                      padx=10, pady=10, width=64, height=24)
        box.pack(fill="both", expand=True, padx=8, pady=(8, 4))
        box.insert("1.0", text)
        box.configure(state="disabled")
        bar = tk.Frame(self, bg=self.BG)
        bar.pack(fill="x", padx=8, pady=(0, 8))
        self.copy_btn = tk.Label(bar, text="📋 複製全部", bg=self.BG, fg=self.FG, font=self.FONT_S,
                                 padx=7, pady=3, cursor="hand2")
        self.copy_btn.pack(side="left")
        self.copy_btn.bind("<Button-1>", lambda e: self._copy())
        if saved_path:
            tk.Label(bar, text=f"已存：{os.path.basename(saved_path)}", bg=self.BG, fg="#888",
                     font=self.FONT_S).pack(side="left", padx=8)
            folder = tk.Label(bar, text="📂 筆記資料夾", bg=self.BG, fg=self.FG, font=self.FONT_S,
                              padx=7, pady=3, cursor="hand2")
            folder.pack(side="left")
            folder.bind("<Button-1>", lambda e: os.startfile(os.path.dirname(saved_path)))
        close = tk.Label(bar, text="關閉", bg=self.BG, fg=self.FG, font=self.FONT_S, padx=7, pady=3, cursor="hand2")
        close.pack(side="right")
        close.bind("<Button-1>", lambda e: self.destroy())
        self.bind("<Escape>", lambda e: self.destroy())
        dark_title_bar_soon(self)  # 跟系統深色模式、深色畫面一致（2026-12-02）

    def _copy(self):
        ok = copy_final_text(self.text, self._watcher)
        self.copy_btn.configure(text="✓ 已複製" if ok else "✗ 剪貼簿忙碌，再按一次")
        after_if_alive(self.copy_btn, 1500, lambda: self.copy_btn.configure(text="📋 複製全部"))


# --- Toast 通知（右下角小提示）--------------------------------------------

class Toast(tk.Toplevel):
    def __init__(self, master, text: str, duration_ms=2500):
        super().__init__(master)
        self.withdraw()
        self.overrideredirect(True)
        self.attributes("-topmost", True)
        self.configure(bg="#1f5f3a")
        self.attributes("-alpha", 0.92)

        tk.Label(self, text=text, bg="#1f5f3a", fg="#c8f5d8",
                 font=("Microsoft JhengHei UI", 10), padx=12, pady=6).pack()

        self.update_idletasks()
        sw, sh = screen_size()
        w, h = self.winfo_reqwidth(), self.winfo_reqheight()
        self.geometry(f"+{sw - w - 20}+{sh - h - 160}")
        dont_steal_focus(self)
        self.deiconify()
        self.after(duration_ms, self.destroy)


# --- 工具列上的文字工具（2026-11-04 併進截圖工具列，桌面只留一條）-------------

class TextPanel(tk.Frame):
    """嵌在截圖工具列裡：兩顆按鈕＋背景的自動修正、打字監看、快捷鍵"""
    BG, FG, HOVER = "#2b2b2b", "#e6e6e6", "#3a3a3a"

    def __init__(self, master, font=("Microsoft JhengHei UI", 11)):
        super().__init__(master, bg=self.BG)
        self._rules = load_dict()
        self._auto_on = tk.BooleanVar(master=self, value=True)   # 預設開啟自動監控
        self._typing_on = tk.BooleanVar(master=self, value=True)
        self._notify_q = queue.Queue()
        self._ui_q = queue.Queue()      # 背景執行緒要改畫面時，把函式丟進來由主執行緒執行
        self._ai_busy = False

        # 董事長 2026-11-04：手動的拿掉，沒空用，要就自動。工具列不放按鈕；這個標籤只用來顯示 AI 處理中，不會出現在畫面上
        self.ai_btn = tk.Label(self, text="", bg=self.BG, fg=self.FG, font=font)

        # 啟動元件
        self._rules_time = None
        self._watcher = ClipboardWatcher(
            # 複製時沒辦法看前後文，只改看到就能確定的；「正式的」不能變「正是的」
            get_rules=lambda: 打字校對.sure_rules(self._current_rules()),
            on_corrected=self._on_corrected,
            on_error=lambda ex: None,
            get_words=lambda: self._typing.words.get(),
        )
        self._learner = 錯字學習.TypoLearner(self._learner_chat, self._notify_q.put)
        self._typing = 打字監看.TypingWatcher(self._current_rules, self._on_typing_fixed, self._learner.self_fixed)
        self._watcher.start()  # 要用到 _typing 的詞表，等它建好才開始
        self._typing.start()
        self._learner.start()

        threading.Thread(target=self._hotkey_loop, daemon=True).start()
        self.after(300, self._poll_notify)

    def add_menu_items(self, menu):
        """不常用的開關收進工具列的 ▾ 選單，工具列才不會太長"""
        sub = tk.Menu(menu, tearoff=0, font=("Microsoft JhengHei UI", 10))
        sub.add_checkbutton(label="打字時自動改錯字", variable=self._typing_on, command=self._toggle_typing)
        sub.add_checkbutton(label="複製時自動修正", variable=self._auto_on, command=self._toggle_auto)
        sub.add_command(label="📖 詞庫管理", command=self.open_dict)
        sub.add_command(label="▶ YouTube 重點（先複製網址）", command=self.youtube_digest)
        menu.add_cascade(label="✍ 文字修正", menu=sub)

    def report_callback_exception(self, *args):
        self.winfo_toplevel().report_callback_exception(*args)  # 交給工具列，黑盒子會記下來

    # --- 自動監控切換 ---
    def _toggle_auto(self):
        if self._auto_on.get():
            self._watcher.start()
        else:
            self._watcher.stop()

    def _current_rules(self) -> dict:
        """詞庫檔有變就重讀：不管從哪個視窗或記事本改的，自動修正馬上用新的"""
        try:
            stamp = os.path.getmtime(DICT_FILE)
        except OSError:
            return self._rules
        if stamp != self._rules_time:
            rules = try_load_dict()
            if rules is None:
                # 剛好讀到寫到一半的檔案（記事本存檔是直接覆寫）：沿用舊詞庫、不記時間，下次再讀。
                # 原本換成空詞庫又記下時間，要等詞庫再被改一次才重讀，中間自動改錯字全停（踩坑 47）
                return self._rules
            self._rules_time, self._rules = stamp, rules
        return self._rules

    def _learner_chat(self):
        return self._typing.model.chat_when_ready if self._typing.model.available() else None

    def _toggle_typing(self):
        if self._typing_on.get():
            self._typing.start()
        else:
            self._typing.stop()

    def _on_typing_fixed(self, pairs):
        self._notify_q.put(typing_fix_message(pairs))

    def _on_corrected(self, original, fixed, count):
        self._notify_q.put(f"✓ 已自動修正 {count} 處錯字")

    def _poll_notify(self):
        """一個提示或回呼出錯，不能讓後面全部停擺：否則 AI 結果回不來，工具列永遠顯示處理中"""
        try:
            self._drain(self._notify_q, lambda msg: Toast(self, msg))
            self._drain(self._ui_q, lambda callback: callback())
        finally:
            self.after(300, self._poll_notify)

    def _drain(self, q, handle):
        while True:
            try:
                item = q.get_nowait()
            except queue.Empty:
                return
            try:
                handle(item)
            except Exception:
                self.report_callback_exception(*sys.exc_info())  # 黑盒子會記下來

    # --- YouTube 重點、原地潤稿 ---
    def youtube_digest(self):
        """剪貼簿裡的 YouTube 網址 → Gemini API 看影片 → 白話筆記視窗（同時存檔）"""
        if self._ai_busy:
            return
        found = yt_digest.find_youtube_url(clipboard_win.get_text() or "")
        if not found:
            Toast(self, "✕ 剪貼簿裡沒有 YouTube 網址：先在網址列按 Ctrl+C", duration_ms=4000)
            return
        url, vid = found
        self._ai_busy = True
        self.ai_btn.configure(text="⏳ 看影片中…")

        def work():
            try:
                text, model = yt_digest.digest(url, yt_digest.load_gemini_key())
                err = None
                try:
                    path = yt_digest.save_note(url, vid, text, model)
                except OSError:  # 重點已經拿到（額度也用了）：存檔失敗照樣顯示，不能整份丟掉
                    path = None
            except yt_digest.YTError as e:
                text, path, err = None, None, str(e)
            except Exception:
                text, path, err = None, None, "發生未預期的錯誤"
            self._ui_q.put(lambda: self._youtube_done(url, text, path, err))

        threading.Thread(target=work, name="工作中：看影片", daemon=True).start()

    def _youtube_done(self, url, text, path, err):
        self._ai_busy = False
        self.ai_btn.configure(text="✨ AI")
        if err:
            Toast(self, f"✕ YouTube 重點失敗：{err}", duration_ms=5000)
            return
        ResultWindow(self, "YouTube 影片重點", f"{url}\n\n{text}", path, watcher=self._watcher)

    def polish_in_place(self, mode):
        """快捷鍵：抓目前輸入框的字 → Claude 處理 → 直接換掉原文（不先跳任何視窗，免得搶走輸入框）"""
        if self._ai_busy:
            Toast(self, "AI 還在處理上一件，等一下再按")  # 不提示的話，按了快捷鍵像是壞掉
            return
        self._ai_busy = True
        self.ai_btn.configure(text=f"⏳ {mode}中…")

        def work():
            self._watcher.paused = True
            self._typing.paused = True  # 全選、貼上的過程不要被打字監看當成使用者在打字
            try:
                status, msg = inplace_polish.run(
                    mode, lambda m, t: claude_ai.rewrite_text(m, t, claude_ai.load_api_key()), inplace_polish.Deps())
            except Exception:
                status, msg = "error", "發生未預期的錯誤"
            finally:
                self._typing.paused = False
                self._watcher.resume()
            self._ui_q.put(lambda: self._polish_done(status, msg))

        threading.Thread(target=work, name="工作中：潤稿", daemon=True).start()

    def _polish_done(self, status, msg):
        self._ai_busy = False
        self.ai_btn.configure(text="✨ AI")
        Toast(self, msg if status != "error" else f"✕ {msg}", duration_ms=2500 if status == "replaced" else 4000)

    def open_dict(self):
        DictEditor(self, load_dict(), on_save=self._on_dict_saved)

    def _on_dict_saved(self, new_rules):
        self._rules = new_rules

    # --- 快捷鍵 ---
    def _hotkey_loop(self):
        for hid, (vk, _) in INPLACE_HOTKEYS.items():
            user32.RegisterHotKey(None, hid, MOD_CONTROL | MOD_ALT | MOD_NOREPEAT, vk)
        msg = wintypes.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:  # 0＝結束、-1＝出錯
            if msg.message == 0x0312 and msg.wParam in INPLACE_HOTKEYS:
                mode = INPLACE_HOTKEYS[msg.wParam][1]
                self._ui_q.put(lambda m=mode: self.polish_in_place(m))


# 2026-11-04 起併進截圖工具列（截圖.pyw 載入 TextPanel），自己不再開視窗。
# 舊的捷徑或排程如果還開到這支，直接結束，桌面才不會多一條。
