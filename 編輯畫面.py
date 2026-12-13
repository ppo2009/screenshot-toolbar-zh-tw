"""截圖後的編輯畫面（從 截圖.pyw 拆出來，2026-11-14 拆檔第 5 批）：畫筆、螢光筆、方框、箭頭、文字、馬賽克筆、
復原、另存新檔、截字、AI 看圖與 AI 改圖。畫圖本身在 圖片標注.py，這裡只管畫面和操作。"""
import ctypes
import os
import threading
import tkinter as tk
from datetime import datetime
from tkinter import filedialog, messagebox

import claude_ai  # AI 看圖、改圖（和文字修正共用）
from PIL import Image, ImageTk
from AI對話 import AI_IMAGE_MAX_SIDE, ChatWindow, image_to_ai_png
from 圖片標注 import (MIN_OP_SIZE, MIN_STEP_RADIUS, MOSAIC_BRUSH, STEP_RADIUS, _dist_to_segment, apply_ai_actions, move_corner, stroke_width,
                      next_step_number, quick_edit_actions, render_ops, scale_ai_ops, step_op_bbox, text_op_bbox)
from 工具紀錄 import log
from 文字辨識 import OCR_FAIL_PREFIX, TextWindow, run_ocr_async
from 螢幕視窗 import cursor_monitor_info, dark_title_bar_soon, monitor_dpi_at_cursor, monitor_info_at, window_frame_heights

user32 = ctypes.windll.user32
SAVE_DIR = os.path.join(os.path.expanduser("~"), "Pictures", "截圖")  # 截圖自動存檔、另存新檔的預設資料夾
UNDO_MAX = 100   # 最多能復原幾步
UNDO_BASES = 10  # 復原紀錄裡最多留幾張不同的底圖（修圖一次換一張）


# 畫圖、修圖搬到 圖片標注.py（2026-11-14 拆檔第 1 批）


class Editor(tk.Toplevel):
    BG, FG, HOVER, ACTIVE = "#2b2b2b", "#e6e6e6", "#3a3a3a", "#06C755"
    TOOLS = [("select", "↖ 選取"), ("pen", "✏ 畫筆"), ("marker", "🖍 螢光筆"), ("rect", "□ 方框"),
             ("arrow", "➜ 箭頭"), ("text", "T 文字"), ("step", "① 編號"), ("mosaic", "▦ 馬賽克")]
    COLORS = ["#FF3B30", "#FFCC00", "#06C755", "#0A84FF", "#000000", "#FFFFFF"]
    WIDTHS = [("細", 3), ("中", 6), ("粗", 12)]
    TEXT_SIZES = {3: 22, 6: 34, 12: 52}

    def __init__(self, master, img, on_done):
        super().__init__(master)
        self.on_done = on_done
        self.base = img.convert("RGB")
        self.ops = []
        self.tool, self.color, self.width = "rect", self.COLORS[0], 6  # 預設方框（董事長 2026-11-04）
        self.cur = None      # 正在拖曳的這一筆
        self.temp = None     # 拖曳時畫在畫布上的預覽
        self.selected_idx = None        # 選取工具：目前選中的 op index
        self._sel_drag_last = None      # 選取工具：上一個拖曳位置（圖像座標）
        self._sel_resize_handle = None  # 選取工具：正在拖曳的角落控制點
        self._sel_resize_from = None    # 選取工具：開始縮放時的（位置, 標注原樣）
        self._sel_changed = False       # 選取工具：這次拖曳記過復原了沒
        self._undo_stack = []  # 復原紀錄：每次動手前的（底圖, 標注）

        self.title("截圖編輯")
        self.configure(bg=self.BG)
        self.attributes("-topmost", True)
        self.protocol("WM_DELETE_WINDOW", self.cancel)

        # 太大的截圖縮小顯示，實際畫在原尺寸上
        work = cursor_monitor_info().rcWork
        ww, wh = work.right - work.left, work.bottom - work.top
        w, h = self.base.size
        self._work, self._work_wh = work, (ww, wh)
        self.s = self._fit_scale()

        font = ("Microsoft JhengHei UI", 10)
        self._build_tool_row(font)
        self._build_ai_menu()
        self._build_style_row(font)
        self.canvas = tk.Canvas(self, width=int(w * self.s), height=int(h * self.s),
                                highlightthickness=0, bg="black", cursor="crosshair")
        self.canvas.pack(padx=6, pady=(0, 2))
        self.bg_id = self.canvas.create_image(0, 0, anchor="nw")
        self._build_ai_bar(font)
        self._bind_keys()

        self.set_tool("rect")
        self.set_color(self.color)
        self.set_width(self.width)
        self.redraw()
        self._place_window(work, ww, wh)
        dark_title_bar_soon(self)  # 跟系統深色模式、深色畫面一致（2026-12-02）

    def _build_tool_row(self, font):
        """第一排：畫筆、方框等工具，文字擷取，AI 看圖"""
        bar = tk.Frame(self, bg=self.BG)
        bar.pack(fill="x", padx=6, pady=4)
        self.tool_btns = {}
        for key, text in self.TOOLS:
            b = self._button(bar, text, lambda k=key: self.set_tool(k), font)
            self.tool_btns[key] = b
        self._sep(bar)
        self.ocr_btn = self._button(bar, "🔤 文字擷取", self.extract_text, font, fg="#7cc4ff")
        self.tool_btns["ocr"] = self.ocr_btn  # 選中時跟其他工具一樣亮綠底
        self.ai_btn = self._button(bar, "✨ AI 看圖", self._show_ai_menu, font, fg="#ffd98a")

    def _build_ai_menu(self):
        """按「✨ AI 看圖」跳出的選單，分三組；最後一項是 AI 改圖"""
        _AI_ICONS = {
            "抓文字":    "🔤  抓文字",
            "翻譯":      "🌐  翻譯",
            "白話解釋":  "💬  白話解釋",
            "找錯誤":    "🔍  找錯誤",
            "幫我看":    "👁  幫我看",
            "寫 Alt 文字": "♿  寫 Alt 文字",
            "轉成技能":  "🛠  轉成技能",
            "轉成腳本":  "📜  轉成腳本",
        }
        _AI_GROUPS = [
            ["抓文字", "翻譯"],
            ["白話解釋", "找錯誤", "幫我看", "寫 Alt 文字"],
            ["轉成技能", "轉成腳本"],
        ]
        self.ai_menu = tk.Menu(self, tearoff=0,
                               font=("Microsoft JhengHei UI", 11),
                               bg="#2b2b2b", fg="#e6e6e6",
                               activebackground="#4a90d9", activeforeground="#ffffff",
                               relief="flat", bd=0)
        first = True
        for group in _AI_GROUPS:
            if not first:
                self.ai_menu.add_separator()
            first = False
            for mode in group:
                label = _AI_ICONS.get(mode, mode)
                self.ai_menu.add_command(label=label, command=lambda m=mode: self.ai_image(m))
        self.ai_menu.add_separator()
        self.ai_menu.add_command(label="✏️  AI 改圖…", command=self._focus_ai_entry)

    def _build_style_row(self, font):
        """第二排：顏色、粗細、復原，右邊是完成／另存／取消"""
        # 按鈕分兩排，筆電小螢幕也放得下：第一排工具，第二排顏色、粗細與完成
        bar = tk.Frame(self, bg=self.BG)
        bar.pack(fill="x", padx=6, pady=(0, 4))
        self.color_btns = {}
        for c in self.COLORS:
            b = tk.Label(bar, text="  ", bg=c, cursor="hand2", relief="flat", bd=2)
            b.pack(side="left", padx=2)
            b.bind("<Button-1>", lambda e, c=c: self.set_color(c))
            self.color_btns[c] = b
        self._sep(bar)
        self.width_btns = {}
        for text, w_ in self.WIDTHS:
            self.width_btns[w_] = self._button(bar, text, lambda w_=w_: self.set_width(w_), font)
        self._sep(bar)
        self._button(bar, "↶ 復原", self.undo, font)
        right = tk.Frame(bar, bg=self.BG)
        right.pack(side="right")
        self._button(right, "✓ 完成", self.finish, font, fg=self.ACTIVE)
        self._button(right, "💾 另存", self.save_as, font)
        self._button(right, "✕ 取消", self.cancel, font)

    def _build_ai_bar(self, font):
        """畫布下方的 AI 改圖輸入列"""
        # AI 改圖輸入列（畫布下方）
        ai_bar = tk.Frame(self, bg=self.BG)
        ai_bar.pack(fill="x", padx=6, pady=(0, 4))
        tk.Label(ai_bar, text="✨ AI：", bg=self.BG, fg="#ffd98a", font=font).pack(side="left")
        self._ai_entry = tk.Entry(ai_bar, font=("Microsoft JhengHei UI", 11),
                                  bg="#2e2e2e", fg="#cccccc", insertbackground="#e6e6e6",
                                  relief="flat", bd=3, highlightthickness=1,
                                  highlightcolor="#4a90d9", highlightbackground="#444")
        self._ai_entry.pack(side="left", fill="x", expand=True, padx=(0, 4))
        self._ai_entry.bind("<Return>", self._on_ai_return)
        self._ai_send_btn = tk.Label(ai_bar, text="送出 ↵", bg="#1a6b3a", fg="white",
                                     font=("Microsoft JhengHei UI", 10), padx=10, pady=3,
                                     cursor="hand2", relief="flat")
        self._ai_send_btn.pack(side="right")
        self._ai_send_btn.bind("<Button-1>", lambda e: self._ai_edit())
        self._ai_send_btn.bind("<Enter>", lambda e: self._ai_send_btn.configure(bg="#22a050"))
        self._ai_send_btn.bind("<Leave>", lambda e: self._ai_send_btn.configure(bg="#1a6b3a"))

    def _bind_keys(self):
        """畫布的滑鼠動作和鍵盤快捷鍵；打字中的鍵不搶（_key_guard）"""
        self.canvas.bind("<ButtonPress-1>", self.press)
        self.canvas.bind("<B1-Motion>", self.drag)
        self.canvas.bind("<ButtonRelease-1>", self.release)
        self.bind("<Control-z>", self._key_guard(lambda e: self.undo()))
        self.bind("<Return>", self._on_return_key)
        self.bind("<Escape>", self._key_guard(self._on_escape, in_input=True))
        self.bind("<Delete>", self._key_guard(self._delete_selected))
        self.bind("<BackSpace>", self._key_guard(self._delete_selected))

    def _place_window(self, work, ww, wh):
        """量好實際高度、太高就縮圖，再擺到滑鼠所在螢幕正中間並拿到前景"""
        self.update_idletasks()
        # 原本只替底下兩列留 100 像素，225% 螢幕上實際要 166，再加標題列 65，大圖時視窗底部壓到工作列、
        # AI 輸入欄被擋住（踩坑 37，量到超出 42 像素）。改成量實際高度再縮圖
        top_frame, bottom_frame = window_frame_heights(monitor_dpi_at_cursor())
        self._chrome_h = self.winfo_reqheight() - self.canvas.winfo_reqheight() + top_frame + bottom_frame
        if self.canvas.winfo_reqheight() + self._chrome_h > wh:
            self._refit_canvas()
            self.redraw()  # 畫布縮小了，圖也要照新的比例重畫，不然右邊和下面會被切掉、點的位置也對不上
            self.update_idletasks()
        x = work.left + (ww - self.winfo_width()) // 2
        y = work.top + (wh - self.winfo_reqheight() - top_frame - bottom_frame) // 2
        self.geometry(f"+{max(work.left, x)}+{max(work.top, y)}")
        self.lift()
        self.focus_force()
        self._bring_to_foreground()

    def _fit_scale(self):
        ww, wh = self._work_wh
        w, h = self.base.size
        chrome = getattr(self, "_chrome_h", None)
        if chrome is None:  # 還沒排版、量不到：先用估計值，排好後會照實際高度再算一次
            return min(1.0, (ww * 0.9) / w, (wh * 0.9 - 100) / h)
        return max(0.05, min(1.0, (ww * 0.9) / w, (wh - chrome) / h))

    def _refit_canvas(self):
        """底圖尺寸變了（裁切、旋轉）：重算縮放比例和畫布大小"""
        self.s = self._fit_scale()
        w, h = self.base.size
        self.canvas.configure(width=int(w * self.s), height=int(h * self.s))

    def _keep_in_work(self):
        """旋轉、裁切後視窗變寬或變高，超出螢幕就搬回正中間；沒超出就不動它"""
        self.update_idletasks()
        top, bottom = window_frame_heights(monitor_dpi_at_cursor())
        w, h = self.winfo_reqwidth(), self.winfo_reqheight() + top + bottom
        x, y = self.winfo_x(), self.winfo_y()
        # 人可能已經把視窗搬到另一個螢幕：看左上角現在在哪個螢幕，不是剛打開時那一個
        work = monitor_info_at(x + 40, y + 10).rcWork
        ww, wh = work.right - work.left, work.bottom - work.top
        if x < work.left or y < work.top or x + w > work.right or y + h > work.bottom:
            self.geometry(f"+{max(work.left, work.left + (ww - w) // 2)}+{max(work.top, work.top + (wh - h) // 2)}")

    # --- 介面小零件 ---
    def _button(self, parent, text, cmd, font, fg=None):
        b = tk.Label(parent, text=text, bg=self.BG, fg=fg or self.FG, font=font, padx=7, pady=3, cursor="hand2")
        b.pack(side="left", padx=1)
        b.bind("<Button-1>", lambda e: cmd())
        b.bind("<Enter>", lambda e: b.configure(bg=self.HOVER) if b.cget("bg") == self.BG else None)
        b.bind("<Leave>", lambda e: b.configure(bg=self.BG) if b.cget("bg") == self.HOVER else None)
        return b

    def _sep(self, parent):
        tk.Frame(parent, bg="#555", width=1, height=22).pack(side="left", padx=6)

    def _highlight(self, btns, chosen):
        for k, b in btns.items():
            b.configure(bg="#1f5f3a" if k == chosen else self.BG)

    def set_tool(self, key):
        if getattr(self, '_text_entry', None):
            self._commit_text()
        if key != "select" and self.selected_idx is not None:
            self.selected_idx = None
            self.redraw()
        self.tool = key
        self._highlight(self.tool_btns, key)
        cursor = "xterm" if key == "text" else ("arrow" if key == "select" else "crosshair")
        self.canvas.configure(cursor=cursor)
        if key not in ("ocr", "select"):
            self.title("截圖編輯")
        elif key == "select":
            self.title("截圖編輯　— 點選標注可移動／拉角縮放（Delete 刪除）")

    def set_color(self, c):
        self.color = c
        for k, b in self.color_btns.items():
            b.configure(relief="solid" if k == c else "flat", highlightthickness=0,
                        bd=3 if k == c else 2)

    def set_width(self, w):
        self.width = w
        self._highlight(self.width_btns, w)

    # --- 繪圖 ---
    def to_img(self, e):
        w, h = self.base.size
        return (min(max(e.x / self.s, 0), w - 1), min(max(e.y / self.s, 0), h - 1))

    def _start_inline_text(self, cx, cy, img_pos):
        entry = tk.Text(self.canvas,
                        font=("Microsoft JhengHei UI", 11),
                        bg="#1a1a1a", fg=self.color,
                        insertbackground=self.color,
                        relief="solid", padx=3, pady=2,
                        width=16, height=1, undo=True,
                        highlightthickness=1,
                        highlightcolor=self.color,
                        highlightbackground=self.color)
        self._text_img_pos = img_pos
        self._text_entry = entry
        self._text_win = self.canvas.create_window(cx, cy, window=entry, anchor="nw", tags="text_entry")
        self.update_idletasks()  # 確保 widget 已 map 後再搶焦點，否則第二次 focus_force 會被舊 widget 清除事件覆蓋
        entry.focus_force()
        entry.bind("<<Modified>>", lambda e: self._fit_text_height(entry))
        # 不用 FocusOut：中文輸入法切換時會誤觸，改成點畫面或換工具才確認

    @staticmethod
    def _fit_text_height(entry):
        """換行就長高，前一行才不會捲到看不見；打字、貼上、刪除都會觸發"""
        lines = int(entry.index("end-1c").split(".")[0])
        entry.configure(height=min(8, lines))
        entry.edit_modified(False)  # 不歸零的話只會通知第一次

    def _commit_text(self):
        entry = getattr(self, '_text_entry', None)
        if not entry:
            return
        self._text_entry = None
        text = entry.get("1.0", "end-1c").rstrip("\n")
        try:
            self.canvas.delete(self._text_win)
            entry.destroy()
        except Exception:
            pass  # 輸入框已經被關掉（換工具、視窗關閉）就不用再刪
        if text:
            self._remember()
            self.ops.append({"kind": "text", "pos": self._text_img_pos, "text": text,
                             "color": self.color, "size": self.TEXT_SIZES[self.width]})
            self.redraw()

    def press(self, e):
        self.canvas.focus_set()  # 點圖就離開 AI 欄：之後按 Delete、Ctrl+Z 才是給圖用（踩坑 35）
        p = self.to_img(e)
        if self.tool == "select":
            if getattr(self, '_text_entry', None):
                self._commit_text()
            # 先檢查角落縮放控制點（只在已有選取時）
            if self.selected_idx is not None:
                h = self._hit_resize_handle(e.x, e.y)
                if h:
                    self._sel_resize_handle = h
                    self._sel_resize_from = (p, dict(self.ops[self.selected_idx]))
                    self._sel_drag_last = p
                    self._sel_changed = False
                    return
            idx = self._hit_test(p[0], p[1])
            self.selected_idx = idx
            self._sel_resize_handle = None
            self._sel_drag_last = p if idx is not None else None
            self._sel_changed = False
            self.redraw()
            return
        if self.tool == "text":
            if getattr(self, '_text_entry', None):
                self._commit_text()
                self.update_idletasks()  # 等舊 widget 完全清除後再建新的
            self._start_inline_text(e.x, e.y, p)
            return
        if self.tool == "step":  # 點一下就放下一個號碼，不用拖
            self._remember()
            self.ops.append({"kind": "step", "pos": p, "n": next_step_number(self.ops), "color": self.color,
                             "r": STEP_RADIUS[self.width]})
            self.redraw()
            return
        self.cur ={"kind": self.tool, "start": p, "points": [p], "color": self.color, "width": self.width}

    def drag(self, e):
        if self.tool == "select":
            if self.selected_idx is not None and self._sel_drag_last is not None:
                p = self.to_img(e)
                dx = p[0] - self._sel_drag_last[0]
                dy = p[1] - self._sel_drag_last[1]
                before = None if self._sel_changed else self._snapshot()
                if getattr(self, '_sel_resize_handle', None):
                    # 每次都從開始的樣子重算：一點一點加的話，慢慢拉時每步不到 1 的零頭會被捨掉，字永遠拉不大
                    start, original = self._sel_resize_from
                    self.ops[self.selected_idx] = dict(original)
                    self._resize_op(self.selected_idx, self._sel_resize_handle, p[0] - start[0], p[1] - start[1])
                else:
                    self._shift_op(self.selected_idx, dx, dy)
                # 一次拖曳只記一筆，而且標注真的變了才記：不然拉沒有作用的角，Ctrl+Z 會像沒反應
                if before is not None and self.ops[self.selected_idx] != before[1][self.selected_idx]:
                    self._remember(before)
                    self._sel_changed = True
                self._sel_drag_last = p
                self.redraw()
            return
        if not self.cur:
            return
        p = self.to_img(e)
        self.cur["points"].append(p)
        if self.temp:
            self.canvas.delete(self.temp)
        s = self.s
        disp = [(x * s, y * s) for x, y in self.cur["points"]]
        (x0, y0), (x1, y1) = disp[0], disp[-1]
        k, c, w = self.tool, self.color, max(1, int(self.width * s))
        if k in ("pen", "marker"):
            self.temp = self.canvas.create_line(*sum(disp, ()), fill=c, width=w * (3 if k == "marker" else 1),
                                                capstyle="round", joinstyle="round",
                                                stipple="gray50" if k == "marker" else "")
        elif k == "rect":
            self.temp = self.canvas.create_rectangle(x0, y0, x1, y1, outline=c, width=w)
        elif k == "arrow":
            self.temp = self.canvas.create_line(x0, y0, x1, y1, fill=c, width=w, arrow="last",
                                                arrowshape=(w * 4 + 8, w * 4 + 8, w * 2 + 4))
        elif k == "mosaic":  # 塗的當下先看灰色筆跡，放開才算出馬賽克（每動一下都重算會卡）
            self.temp = self.canvas.create_line(*sum(disp, ()), fill="#888888", width=max(2, int(self.width * MOSAIC_BRUSH * s)),
                                                capstyle="round", joinstyle="round", stipple="gray50")
        elif k == "ocr":  # 文字擷取：藍色虛線框
            self.temp = self.canvas.create_rectangle(x0, y0, x1, y1, outline="#0A84FF", width=2, dash=(6, 3))

    def release(self, e):
        if self.tool == "select":
            self._sel_drag_last = None
            self._sel_resize_handle = None
            return
        if not self.cur:
            return
        op, self.cur = self.cur, None
        if self.temp:
            self.canvas.delete(self.temp)
            self.temp = None
        (x0, y0), (x1, y1) = op["start"], self.to_img(e)
        box = (int(min(x0, x1)), int(min(y0, y1)), int(max(x0, x1)), int(max(y0, y1)))
        kind = op["kind"]
        if kind == "ocr":  # 只辨識框裡的字，不畫到圖上
            if box[2] - box[0] >= 5 and box[3] - box[1] >= 5:
                self.ocr_region(box)
            return
        if kind in ("pen", "marker"):
            new = {"kind": kind, "points": op["points"], "color": op["color"], "width": op["width"]}
        elif kind == "mosaic":
            new = {"kind": "mosaic_pen", "points": op["points"], "color": op["color"], "width": op["width"]}
        elif kind == "rect":
            if box[2] - box[0] < 3 or box[3] - box[1] < 3:
                return  # 只是點一下，不算
            new = {"kind": kind, "box": box, "color": op["color"], "width": op["width"]}
        else:  # arrow
            if abs(x1 - x0) + abs(y1 - y0) < 6:
                return
            new = {"kind": "arrow", "line": (x0, y0, x1, y1), "color": op["color"], "width": op["width"]}
        self._remember()
        self.ops.append(new)
        self.redraw()

    def redraw(self):
        img = render_ops(self.base, self.ops)
        if self.s < 1:
            img = img.resize((int(img.width * self.s), int(img.height * self.s)), Image.LANCZOS)
        self.photo = ImageTk.PhotoImage(img)
        self.canvas.itemconfigure(self.bg_id, image=self.photo)
        self.canvas.delete("sel_overlay")
        if self.selected_idx is not None and 0 <= self.selected_idx < len(self.ops):
            bbox = self._op_bbox(self.ops[self.selected_idx])
            if bbox:
                x0, y0, x1, y1 = (v * self.s for v in bbox)
                pad = 5
                self.canvas.create_rectangle(x0 - pad, y0 - pad, x1 + pad, y1 + pad,
                                             outline="#06C755", width=2, dash=(6, 3),
                                             tags="sel_overlay")
                H = 5  # 控制點半徑（畫布像素）
                for cx, cy in [(x0 - pad, y0 - pad), (x1 + pad, y0 - pad),
                               (x0 - pad, y1 + pad), (x1 + pad, y1 + pad)]:
                    self.canvas.create_rectangle(cx - H, cy - H, cx + H, cy + H,
                                                 fill="#06C755", outline="white",
                                                 tags="sel_overlay")

    def _snapshot(self):
        # 標注要各複製一份：移動、縮放是直接改原本那個 dict
        return self.base, [dict(op) for op in self.ops]

    def _remember(self, snapshot=None):
        """動手前先記下現在的樣子，Ctrl+Z 就退回來。不能用標注數量對帳：刪掉再畫，數量會剛好一樣（踩坑 81）"""
        self._undo_stack.append(snapshot or self._snapshot())
        del self._undo_stack[:-UNDO_MAX]
        while len({id(base) for base, _ in self._undo_stack}) > UNDO_BASES:  # 4K 底圖一張約 24 MB
            self._undo_stack.pop(0)

    def undo(self):
        if not self._undo_stack:
            return
        old_base, old_ops = self._undo_stack.pop()
        size_changed = old_base.size != self.base.size
        self.base, self.ops = old_base, old_ops
        if size_changed:
            self._refit_canvas()
            self._keep_in_work()
        self.selected_idx = None
        self.redraw()

    def _hit_test(self, px, py):
        """找出 (px, py)（圖像座標）命中的最上層標注 index；沒有就回傳 None"""
        THRESH = max(8.0, 10.0 / self.s)
        for i in range(len(self.ops) - 1, -1, -1):
            op = self.ops[i]
            kind = op["kind"]
            if kind in ("rect", "mosaic"):
                x0, y0, x1, y1 = op["box"]
                if x0 - THRESH <= px <= x1 + THRESH and y0 - THRESH <= py <= y1 + THRESH:
                    return i
            elif kind in ("text", "step"):
                x0, y0, x1, y1 = text_op_bbox(op) if kind == "text" else step_op_bbox(op)
                if x0 - THRESH <= px <= x1 + THRESH and y0 - THRESH <= py <= y1 + THRESH:
                    return i
            elif kind == "arrow":
                x0, y0, x1, y1 = op["line"]
                if _dist_to_segment(px, py, x0, y0, x1, y1) < THRESH + op["width"]:
                    return i
            elif kind in ("pen", "marker", "mosaic_pen"):
                thresh = THRESH + stroke_width(op) / 2
                pts = op["points"]
                if len(pts) == 1:  # 只點一下的筆畫
                    pts = pts * 2
                for j in range(len(pts) - 1):
                    ax, ay = pts[j]
                    bx, by = pts[j + 1]
                    if _dist_to_segment(px, py, ax, ay, bx, by) < thresh:
                        return i
        return None

    def _op_bbox(self, op):
        """回傳 op 的邊界框 (x0, y0, x1, y1) in image coords"""
        kind = op["kind"]
        if kind in ("rect", "mosaic"):
            return op["box"]
        elif kind == "text":
            return text_op_bbox(op)
        elif kind == "step":
            return step_op_bbox(op)
        elif kind == "arrow":
            x0, y0, x1, y1 = op["line"]
            return (min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1))
        elif kind in ("pen", "marker", "mosaic_pen"):
            pts = op["points"]
            xs = [p[0] for p in pts]
            ys = [p[1] for p in pts]
            pad = stroke_width(op) / 2
            return (min(xs) - pad, min(ys) - pad, max(xs) + pad, max(ys) + pad)
        return None

    def _shift_op(self, idx, dx, dy):
        """把 ops[idx] 整體平移 (dx, dy) 圖像像素"""
        op = self.ops[idx]
        kind = op["kind"]
        if kind in ("rect", "mosaic"):
            x0, y0, x1, y1 = op["box"]
            op["box"] = (x0 + dx, y0 + dy, x1 + dx, y1 + dy)
        elif kind in ("text", "step"):
            tx, ty = op["pos"]
            op["pos"] = (tx + dx, ty + dy)
        elif kind == "arrow":
            x0, y0, x1, y1 = op["line"]
            op["line"] = (x0 + dx, y0 + dy, x1 + dx, y1 + dy)
        elif kind in ("pen", "marker", "mosaic_pen"):
            op["points"] = [(x + dx, y + dy) for x, y in op["points"]]

    def _hit_resize_handle(self, cx, cy):
        """cx, cy 為畫布座標；回傳命中的角落名稱（'nw'/'ne'/'sw'/'se'），否則 None"""
        if not (0 <= self.selected_idx < len(self.ops)):
            return None
        bbox = self._op_bbox(self.ops[self.selected_idx])
        if not bbox:
            return None
        bx0, by0, bx1, by1 = (v * self.s for v in bbox)
        pad, thresh = 5, 10
        corners = {
            'nw': (bx0 - pad, by0 - pad), 'ne': (bx1 + pad, by0 - pad),
            'sw': (bx0 - pad, by1 + pad), 'se': (bx1 + pad, by1 + pad),
        }
        for name, (hx, hy) in corners.items():
            if abs(cx - hx) <= thresh and abs(cy - hy) <= thresh:
                return name
        return None

    def _resize_op(self, idx, handle, dx, dy):
        """縮放 ops[idx]：dx, dy 為圖像座標的位移"""
        op = self.ops[idx]
        kind = op["kind"]
        if kind in ("rect", "mosaic"):
            # 拉過對邊就停在對邊旁：框翻過來的話畫圖會出錯，「完成」「另存」都按不動（踩坑 35）
            x0, y0, x1, y1 = op["box"]
            if 'w' in handle: x0 = min(x0 + dx, x1 - MIN_OP_SIZE)
            if 'e' in handle: x1 = max(x1 + dx, x0 + MIN_OP_SIZE)
            if 'n' in handle: y0 = min(y0 + dy, y1 - MIN_OP_SIZE)
            if 's' in handle: y1 = max(y1 + dy, y0 + MIN_OP_SIZE)
            op["box"] = (x0, y0, x1, y1)
        elif kind == "text":
            tx, ty = op["pos"]
            # 四個角落都能調整字型大小（se→放大；nw→縮小並移位）
            delta = int((dx - dy) / 2) if handle in ('ne',) else \
                    int((-dx + dy) / 2) if handle in ('sw',) else \
                    int((-dx - dy) / 2) if handle in ('nw',) else \
                    int((dx + dy) / 2)
            op["size"] = max(14, op["size"] + delta)
            if 'w' in handle:
                op["pos"] = (tx + dx, ty)
            if 'n' in handle:
                op["pos"] = (op["pos"][0], op["pos"][1] + dy)
        elif kind == "step":  # 圓心不動，往外拉變大、往內拉變小
            grow = {"se": dx + dy, "nw": -dx - dy, "ne": dx - dy, "sw": -dx + dy}[handle] / 2
            op["r"] = max(MIN_STEP_RADIUS, round(op["r"] + grow))
        elif kind == "arrow":
            # 箭頭可能是從右往左、從下往上畫的，不能固定當成終點在右下
            op["line"] = move_corner(op["line"], dx, dy, 'w' in handle, 'n' in handle)
        elif kind in ("pen", "marker", "mosaic_pen"):
            # 只能拉右下角；用筆畫真正的點算，外框多留的筆寬不能一起縮放
            if handle != 'se':
                return
            xs, ys = [p[0] for p in op["points"]], [p[1] for p in op["points"]]
            bx0, by0, bw, bh = min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys)
            # 最小留 MIN_OP_SIZE：縮成一條線或翻面之後，就再也拉不回原本的形狀
            sx = max(bw + dx, min(bw, MIN_OP_SIZE)) / bw if bw >= 1 else 1
            sy = max(bh + dy, min(bh, MIN_OP_SIZE)) / bh if bh >= 1 else 1
            op["points"] = [(bx0 + (x - bx0) * sx, by0 + (y - by0) * sy)
                            for x, y in op["points"]]

    def _delete_selected(self, _e=None):
        if getattr(self, '_text_entry', None):
            return
        if self.tool == "select" and self.selected_idx is not None and 0 <= self.selected_idx < len(self.ops):
            self._remember()
            self.ops.pop(self.selected_idx)
            self.selected_idx = None
            self.redraw()

    def extract_text(self):
        """切到「文字擷取」：在圖上拉框，只複製框裡的字"""
        self.set_tool("ocr")
        self.title("截圖編輯　— 用滑鼠框出要複製的文字")

    def ocr_region(self, box):
        if self.ocr_btn.cget("text").startswith("⏳"):
            return
        self.ocr_btn.configure(text="⏳ 辨識中…")
        # 框的位置短暫留在畫面上，讓人知道辨識的是哪一塊
        s = self.s
        mark = self.canvas.create_rectangle(box[0] * s, box[1] * s, box[2] * s, box[3] * s,
                                            outline="#0A84FF", width=2)

        def show(text):
            if self.winfo_exists():
                self.ocr_btn.configure(text="🔤 文字擷取")
                self.canvas.delete(mark)
            TextWindow(self.master, text, failed=text.startswith(OCR_FAIL_PREFIX))

        run_ocr_async(self, self.base.crop(box), show)  # 用原圖辨識，畫上去的線不會干擾

    def _show_ai_menu(self):
        x, y = self.ai_btn.winfo_rootx(), self.ai_btn.winfo_rooty() + self.ai_btn.winfo_height()
        self.ai_menu.tk_popup(x, y)

    def ai_image(self, mode):
        """整張圖（含畫上去的標註）送 Claude 抓文字／翻譯／白話解釋，結果用文字視窗顯示並自動複製"""
        if self.ai_btn.cget("text").startswith("⏳"):
            return
        self._commit_text()
        self.ai_btn.configure(text=f"⏳ {mode}中…")
        png = image_to_ai_png(render_ops(self.base, self.ops))
        result = {}

        def work():
            try:
                result["text"] = claude_ai.describe_image(mode, png, claude_ai.load_api_key())
            except claude_ai.AIError as ex:
                result.update(failed=True, text=f"（AI {mode}失敗：{ex}）")
            except Exception:
                result.update(failed=True, text=f"（AI {mode}失敗：發生未預期的錯誤）")

        def poll():
            if "text" not in result:
                self.after(200, poll)
                return
            if self.winfo_exists():
                self.ai_btn.configure(text="✨ AI 看圖")
            if hasattr(self.master, "_last_ai_mode"):
                self.master._last_ai_mode = mode
            failed = result.get("failed", False)
            if mode == "白話解釋" and not failed:
                ChatWindow(self.master, png, result["text"])
            else:
                TextWindow(self.master, result["text"], failed=failed)

        threading.Thread(target=work, daemon=True).start()
        self.after(200, poll)

    def _focus_ai_entry(self):
        """從 AI 選單點「AI 改圖…」：焦點跳到底部輸入欄並閃爍提示"""
        self._ai_entry.configure(state="normal")
        self._ai_entry.focus_set()
        self._ai_entry.select_range(0, "end")
        orig_bg = self._ai_entry.cget("highlightbackground")
        for i, color in enumerate(["#ffd98a", orig_bg, "#ffd98a", orig_bg]):
            self._ai_entry.after(i * 180, lambda c=color: (
                self._ai_entry.configure(highlightbackground=c)
                if self._ai_entry.winfo_exists() else None))

    def _on_ai_return(self, e):
        if self._is_foreground():
            self._ai_edit()
        return "break"  # 不讓 Enter 再往上傳到編輯視窗的「完成」

    def _ai_edit(self):
        """AI 改圖：依自然語言指令在截圖上加標注"""
        instruction = self._ai_entry.get().strip()
        if not instruction:
            return
        if self._ai_send_btn.cget("text").startswith("⏳"):
            return
        self._commit_text()
        local = quick_edit_actions(instruction)
        if local:  # 調亮、調暗、黑白、旋轉：本機直接做，不連網、不花額度
            self._apply_actions(local, "本機")
            return
        self._ai_send_btn.configure(text="⏳ 思考中…", bg="#666")
        self._ai_entry.configure(state="disabled")

        current = render_ops(self.base, self.ops)
        png = image_to_ai_png(current)
        k = min(1.0, AI_IMAGE_MAX_SIDE / max(current.size))
        sw, sh = max(1, int(current.width * k)), max(1, int(current.height * k))
        key = claude_ai.load_api_key()
        asked_base = self.base
        result = {}

        def work():
            try:
                result["ops"] = scale_ai_ops(claude_ai.edit_image(instruction, png, sw, sh, key), 1 / k)
            except claude_ai.AIError as ex:
                result["ops"] = []
                result["err"] = str(ex)
            except Exception as ex:
                result["ops"] = []
                result["err"] = f"發生未預期的錯誤：{ex}"

        def poll():
            if "ops" not in result:
                self.after(200, poll)
                return
            if not self.winfo_exists():
                return
            self._ai_send_btn.configure(text="送出 ↵", bg="#1a6b3a")
            self._ai_entry.configure(state="normal")
            if result.get("err"):
                self.title(f"截圖編輯　✗ {result['err'][:80]}")
                self.after(6000, lambda: self.title("截圖編輯") if self.winfo_exists() else None)
                return
            if self.base is not asked_base:  # 等的時候旋轉、裁切或復原過：AI 回的位置是照舊圖算的
                self.title("截圖編輯　✗ 等 AI 的時候圖換過了，位置會跑掉，沒有套用；請再送一次")
                self.after(6000, lambda: self.title("截圖編輯") if self.winfo_exists() else None)
                return
            actions = result["ops"]
            if not actions:
                self.title("截圖編輯　— AI 沒找到要改的地方，換個說法試試")
                self.after(4000, lambda: self.title("截圖編輯") if self.winfo_exists() else None)
                return
            self._apply_actions(actions, "AI")

        threading.Thread(target=work, daemon=True).start()
        self.after(200, poll)

    def _apply_actions(self, actions, who):
        """把標注／修圖動作套到圖上，整批記進復原紀錄；who 是「AI」或「本機」"""
        before = self._snapshot()
        old_base = self.base
        try:
            new_base, new_ops = apply_ai_actions(self.base, self.ops, actions)
            render_ops(new_base, new_ops)  # 先試畫一次，畫不出來就不套用
        except Exception as ex:
            self.title(f"截圖編輯　✗ {who}的動作套用失敗：{ex}"[:80])
            return
        self._remember(before)
        self.base, self.ops = new_base, new_ops
        if new_base.size != old_base.size:
            self._refit_canvas()
            self._keep_in_work()
        self.selected_idx = None
        self.redraw()
        self._ai_entry.delete(0, "end")
        n_ann = sum(a["kind"] in claude_ai.ANNOTATE_KINDS for a in actions)
        n_adj = len(actions) - n_ann
        done = "、".join(s for s in (f"{n_ann} 個標注" if n_ann else "",
                                     f"{n_adj} 個修圖" if n_adj else "") if s)
        self.title(f"截圖編輯　✓ {who}做了 {done}（Ctrl+Z 可整批復原）")
        self.after(3000, lambda: self.title("截圖編輯") if self.winfo_exists() else None)

    def _on_escape(self, _e=None):
        if getattr(self, '_text_entry', None):
            entry = self._text_entry
            self._text_entry = None
            try:
                self.canvas.delete(self._text_win)
                entry.destroy()
            except Exception:
                pass  # 輸入框已經被關掉就不用再刪
            self.canvas.focus_set()
        elif getattr(_e, "widget", None) is getattr(self, "_ai_entry", None):
            self.canvas.focus_set()  # AI 欄按 Esc 只是離開輸入欄，不能把畫好的全部丟掉（踩坑 35）
        else:
            self.cancel()

    # --- 結束 ---
    def save_as(self):
        self._commit_text()
        try:
            os.makedirs(SAVE_DIR, exist_ok=True)
        except OSError as ex:  # 預設資料夾建不起來，還是可以自己選別的地方
            log(f"截圖資料夾建不起來：{ex!r}")
        path = filedialog.asksaveasfilename(parent=self, initialdir=SAVE_DIR, defaultextension=".png",
                                            initialfile=datetime.now().strftime("截圖_%Y%m%d_%H%M%S.png"),
                                            filetypes=[("PNG 圖片", "*.png"), ("JPG 圖片", "*.jpg")])
        if not path:
            return
        try:
            render_ops(self.base, self.ops).save(path)
        except (OSError, ValueError) as ex:  # 資料夾不見、硬碟滿、沒權限、副檔名認不得；不說的話會以為存好了（踩坑 84）
            log(f"編輯畫面另存失敗：{path}：{ex!r}")
            messagebox.showerror(parent=self, title="截圖編輯", message=f"另存失敗，圖沒有存起來：\n{path}\n\n原因：{ex}")
            return
        self.title("截圖編輯　✓ 已另存")

    def _is_foreground(self):
        try:
            return int(user32.GetForegroundWindow() or 0) == int(self.wm_frame(), 16)
        except Exception:
            return False

    def _bring_to_foreground(self):
        # 編輯視窗是使用者按截圖才開的：讓它成為 Windows 前景，開好就能直接按 Enter
        try:
            user32.SetForegroundWindow(int(self.wm_frame(), 16))
        except Exception:
            pass  # 搶不到前景只是要多點一下視窗，不影響編輯

    def _key_guard(self, handler, in_input=False):
        """會動到截圖的快捷鍵（Esc、Delete、Ctrl+Z…）只在編輯視窗是前景時才動作。
        綁在整個視窗上，輸入欄裡按的鍵也會傳上來：在 AI 欄按退格會刪掉選中的方框、在文字框按 Ctrl+Z
        會刪掉前一個標注（踩坑 35）。所以按鍵來自輸入欄時只給輸入欄自己用（in_input=True 的除外）"""
        def run(e):
            if not self._is_foreground():
                log(f"編輯視窗忽略按鍵 {getattr(e, 'keysym', '?')}：不是前景視窗")
                return "break"
            if not in_input and isinstance(getattr(e, "widget", None), (tk.Entry, tk.Text)):
                return None
            return handler(e)
        return run

    def _on_return_key(self, e):
        # 編輯視窗剛開時 Windows 前景常是工具列，別處按的 Enter 會被 Tk 轉給編輯視窗，誤按「完成」
        if not self._is_foreground():
            log(f"編輯視窗忽略 Enter：不是前景視窗（元件={e.widget}）")
            return "break"
        if isinstance(e.widget, (tk.Entry, tk.Text)):
            return None  # 在打文字標注：Enter 是換行，不是完成（規格第 4 節第 5 條）
        self.finish()
        return "break"

    def finish(self):
        self._commit_text()
        img = render_ops(self.base, self.ops)
        self._close()
        self.on_done(img)

    def cancel(self):
        self._text_entry = None
        self._close()
        self.on_done(None)

    def _close(self):
        """關視窗並馬上放掉大圖：視窗和按鈕互相參照，等循環回收要很久（踩坑 70）"""
        self.destroy()
        self._undo_stack.clear()
        self.base = self.photo = None
