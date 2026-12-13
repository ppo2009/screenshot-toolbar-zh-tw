"""AI 看圖對話視窗與送給 AI 前的準備（從 截圖.pyw 拆出來，2026-11-14 拆檔第 3 批）：
白話解釋後繼續追問的對話視窗、把截圖縮成 AI 看得剛好的大小、把網頁變成純文字。"""
import base64
import html
import io
import re
import threading
import tkinter as tk
import urllib.parse
import urllib.request

import claude_ai  # AI 看圖（和文字修正共用）
from PIL import Image
from 螢幕視窗 import dark_title_bar_soon


class ChatWindow(tk.Toplevel):
    """AI 多輪對話視窗（白話解釋後繼續追問）"""
    BG = "#2b2b2b"
    CHAT_BG = "#1e1e1e"
    FG = "#e6e6e6"
    FOLLOW_UP_RULE = "如果使用者問後續問題，根據截圖和對話回答，繁體中文白話，5 句以內。"
    MODE_LABELS = {  # 模式 → 選單上看到的字
        "抓文字": "🔤 抓文字",
        "翻譯": "🌐 翻譯",
        "白話解釋": "💬 白話解釋",
        "找錯誤": "🔍 找錯誤",
        "幫我看": "👁 幫我看",
        "寫 Alt 文字": "♿ 寫 Alt 文字",
        "轉成技能": "🛠 轉成技能",
        "轉成腳本": "📜 轉成腳本",
    }

    def __init__(self, master, png_bytes: bytes, initial_reply: str):
        super().__init__(master)
        self.title("AI 看圖對話")
        self.configure(bg=self.BG)
        self.attributes("-topmost", True)
        self.resizable(True, True)
        self.minsize(420, 360)

        self._key = claude_ai.load_api_key()
        self._png_bytes = png_bytes
        self._img_b64 = base64.b64encode(png_bytes).decode("ascii")
        self._mode = "白話解釋"
        self._messages = self._first_turn(initial_reply)
        self._system = self._system_for(self._mode)
        # 每切一次模式就換一個編號；AI 回來時編號不是最新的就丟掉。分析要好幾秒，期間還能再切模式，
        # 晚回來的舊模式結果會蓋掉新的、追問回答也會接進新模式的對話（踩坑 50）
        self._gen = 0
        self._busy = False  # 正在等 AI；「傳送」是標籤不是按鈕，擋不了連點

        self._build_mode_bar()
        self._build_chat_area()
        self._build_input_bar()
        self.bind("<Escape>", lambda e: self.destroy())
        self._insert_msg("AI", initial_reply)
        dark_title_bar_soon(self)  # 跟系統深色模式、深色畫面一致（2026-12-02）
        self.lift()
        self._entry.focus_set()

    # --- 畫面 ---
    def _build_mode_bar(self):
        """最上面的「模式：」選單，切模式就用同一張截圖重新分析"""
        mode_bar = tk.Frame(self, bg="#3a3a3a")
        mode_bar.pack(fill="x", padx=8, pady=(8, 0))
        tk.Label(mode_bar, text="模式：", bg="#3a3a3a", fg="#aaaaaa",
                 font=("Microsoft JhengHei UI", 9)).pack(side="left")
        self._mode_var = tk.StringVar(value=self.MODE_LABELS["白話解釋"])
        mode_menu = tk.OptionMenu(mode_bar, self._mode_var,
                                  *[self.MODE_LABELS.get(m, m) for m in claude_ai.IMAGE_MODES])
        mode_menu.config(bg="#2b2b2b", fg=self.FG, activebackground="#4a90d9",
                         activeforeground="#ffffff", relief="flat",
                         font=("Microsoft JhengHei UI", 9), highlightthickness=0,
                         indicatoron=True)
        mode_menu["menu"].config(bg="#2b2b2b", fg=self.FG,
                                 activebackground="#4a90d9", activeforeground="#ffffff",
                                 font=("Microsoft JhengHei UI", 10), bd=0)
        mode_menu.pack(side="left")

        def on_mode_change(*_):
            label = self._mode_var.get()
            mode = next((k for k, v in self.MODE_LABELS.items() if v == label), label)
            self._switch_mode(mode)
        self._mode_var.trace_add("write", on_mode_change)

    def _build_chat_area(self):
        """中間的對話紀錄（只能看，不能改）"""
        frame = tk.Frame(self, bg=self.BG)
        frame.pack(fill="both", expand=True, padx=8, pady=(4, 4))
        self._chat = tk.Text(frame, wrap="word", font=("Microsoft JhengHei UI", 11),
                             bg=self.CHAT_BG, fg=self.FG, relief="flat", state="disabled",
                             padx=8, pady=8, cursor="arrow")
        scrollbar = tk.Scrollbar(frame, command=self._chat.yview)
        self._chat.configure(yscrollcommand=scrollbar.set)
        scrollbar.pack(side="right", fill="y")
        self._chat.pack(fill="both", expand=True)

    def _build_input_bar(self):
        """最下面的輸入框和「傳送」：Enter 送出、Shift+Enter 換行"""
        bar = tk.Frame(self, bg=self.BG)
        bar.pack(fill="x", padx=8, pady=(0, 8))
        self._entry = tk.Text(bar, height=3, wrap="word", font=("Microsoft JhengHei UI", 11),
                              bg="#3a3a3a", fg=self.FG, insertbackground=self.FG, relief="flat",
                              padx=6, pady=4)
        self._entry.pack(side="left", fill="both", expand=True)
        self._entry.bind("<Return>", self._on_return)
        send_label = tk.Label(bar, text="傳送\n↵", bg="#0078d4", fg="white", padx=10,
                              font=("Microsoft JhengHei UI", 10), cursor="hand2")
        send_label.pack(side="right", fill="y", padx=(6, 0))
        send_label.bind("<Button-1>", lambda e: self._send())

    def _insert_msg(self, role, text):
        self._chat.configure(state="normal")
        self._chat.tag_configure("ai", foreground="#7ec8e3")
        self._chat.tag_configure("user", foreground="#aad4f5")
        tag = "ai" if role == "AI" else "user"
        label = "🤖 AI" if role == "AI" else "👤 你"
        self._chat.insert("end", label + "\n", tag)
        self._chat.insert("end", text.strip() + "\n\n")
        self._chat.configure(state="disabled")
        self._chat.see("end")

    def _clear_chat(self):
        self._chat.configure(state="normal")
        self._chat.delete("1.0", "end")
        self._chat.configure(state="disabled")

    # --- 對話內容 ---
    def _first_turn(self, reply):
        """對話的開頭：使用者給截圖、AI 回第一次的分析"""
        return [
            {"role": "user", "content": [
                {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": self._img_b64}},
                {"type": "text", "text": "請處理這張截圖。"},
            ]},
            {"role": "assistant", "content": reply},
        ]

    def _system_for(self, mode):
        return claude_ai.IMAGE_MODES[mode] + self.FOLLOW_UP_RULE

    def _ask_in_background(self, ask, on_reply):
        """在背景問 AI，問完回到畫面執行緒呼叫 on_reply(回覆, 是否出錯)，再把輸入框打開。
        等的途中切了模式（_gen 變了）或視窗關了，就把結果丟掉（踩坑 50）"""
        result = {}
        gen = self._gen
        self._busy = True

        def work():
            try:
                result["out"] = ask()
            except Exception as e:  # AI 的錯誤和其他意外都一樣：顯示在對話裡，不能讓視窗一直卡在等待
                result["err"] = True  # 要先記：等的那邊看到 out 就當作做完了
                result["out"] = f"（錯誤：{e}）"

        def poll():
            if "out" not in result:
                if self.winfo_exists():
                    self.after(200, poll)
                return
            if not self.winfo_exists() or gen != self._gen:
                return
            self._busy = False
            self._entry.configure(state="normal")  # 先打開，失敗時才放得回使用者打的字
            on_reply(result["out"], result.get("err", False))
            self._entry.focus_set()

        threading.Thread(target=work, daemon=True).start()
        self.after(200, poll)

    def _on_return(self, event):
        if not (event.state & 0x1):  # Shift 沒按 → 送出
            self._send()
            return "break"

    def _send(self):
        """送出追問"""
        if self._busy:
            return
        text = self._entry.get("1.0", "end").strip()
        if not text:
            return
        self._entry.delete("1.0", "end")
        self._entry.configure(state="disabled")
        self._insert_msg("你", text)
        messages = self._messages + [{"role": "user", "content": text}]

        def show(reply, failed):
            self._insert_msg("AI", reply)
            if failed:  # 沒問成的問題和錯誤訊息都不放進對話紀錄；打的字放回輸入框，再按一次就好
                self._entry.insert("1.0", text)
            else:
                self._messages = messages + [{"role": "assistant", "content": reply}]

        self._ask_in_background(lambda: claude_ai.chat(messages, self._key, system=self._system), show)

    def _switch_mode(self, new_mode):
        """切換 AI 模式：重新分析同一張截圖，清空對話重來"""
        if new_mode == self._mode:
            return
        self._mode = new_mode
        self._system = self._system_for(new_mode)
        self._clear_chat()
        self._entry.configure(state="disabled")
        self._insert_msg("AI", f"⏳ 正在用「{new_mode}」分析…")
        self._gen += 1

        def show(reply, failed):
            self._messages = self._first_turn(reply)
            if failed:
                del self._messages[1:]  # 錯誤訊息不是 AI 的回答，只留截圖；還是可以直接追問
                self._mode = None  # 再選同一個模式就重試
            self._clear_chat()
            self._insert_msg("AI", reply)

        self._ask_in_background(lambda: claude_ai.describe_image(new_mode, self._png_bytes, self._key), show)


AI_IMAGE_MAX_SIDE = 1568  # Claude 看圖超過這個邊長也會先縮，先縮好省流量和額度


def image_to_ai_png(img):
    """縮到長邊不超過 AI_IMAGE_MAX_SIDE，轉成 PNG bytes 給 Claude 看"""
    img = img.convert("RGB")
    k = AI_IMAGE_MAX_SIDE / max(img.size)
    if k < 1:
        img = img.resize((max(1, int(img.width * k)), max(1, int(img.height * k))), Image.LANCZOS)
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()


def ascii_url(url):
    """網址裡的中文換成網路上能用的寫法（網域用 IDNA、路徑和參數用 %xx）；已經編碼過的 %xx 不動"""
    parts = urllib.parse.urlsplit(url.strip())
    netloc, host = parts.netloc, parts.hostname or ""
    if not host.isascii():
        netloc = host.encode("idna").decode("ascii") + (f":{parts.port}" if parts.port else "")
    safe = "%/:;@!$&'()*+,=~?[]"
    return urllib.parse.urlunsplit((parts.scheme, netloc, urllib.parse.quote(parts.path, safe=safe),
                                    urllib.parse.quote(parts.query, safe=safe), ""))


def fetch_url_text(url, timeout=15):
    """抓網頁、拿掉 script/style 和 HTML 標籤，回傳截到 AI_MAX_CHARS 的純文字"""
    req = urllib.request.Request(ascii_url(url), headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        charset = r.headers.get_content_charset()
        raw = r.read(2 * 1024 * 1024)
    if not charset:  # 標頭沒寫：看網頁開頭的 <meta charset>（台灣老網站常只在這裡寫 Big5，踩坑 51）
        m = re.search(rb"""<meta[^>]+charset\s*=\s*["']?([\w-]+)""", raw[:4096], re.I)
        charset = m.group(1).decode("ascii") if m else "utf-8"
    try:
        html_text = raw.decode(charset, errors="replace")
    except LookupError:  # 不認得的編碼名稱
        html_text = raw.decode("utf-8", errors="replace")
    html_text = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", "", html_text)
    text = html.unescape(re.sub(r"<[^>]+>", " ", html_text))
    text = re.sub(r"\s{2,}", "\n", text).strip()
    return text[:claude_ai.AI_MAX_CHARS]
