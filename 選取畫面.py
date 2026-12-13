"""選取範圍的全螢幕遮罩（從 截圖.pyw 拆出來，2026-11-14 拆檔第 4 批）：拖曳框選、✂ 截圖框完先調整（仿 LINE，
八個控制點、框內畫紅框）、框下方的工具排。選好後呼叫 on_done(圖)，要做什麼由工具列（Toolbar.done）決定。"""
import tkinter as tk

from PIL import ImageEnhance, ImageGrab, ImageTk
from 圖片標注 import render_ops
from 框選幾何 import bar_position, hit_test, mark_box, resize_box
from 螢幕視窗 import monitor_info_at, snap_windows, virtual_screen, window_at, windows_above_overlay


# --- 框完先調整（仿 LINE，董事長 2026-11-04）：範圍的計算不碰畫面，方便測試 -------


CURSORS = {"n": "sb_v_double_arrow", "s": "sb_v_double_arrow", "w": "sb_h_double_arrow", "e": "sb_h_double_arrow",
           "nw": "size_nw_se", "se": "size_nw_se", "ne": "size_ne_sw", "sw": "size_ne_sw", "move": "crosshair"}
MARK_COLOR, MARK_WIDTH = "#FF3B30", 6
SELECT_ACTIONS = [("□ 方框", "edit"), ("▦ 馬賽克", "mosaic"), ("🔤 文字", "ocr"), ("🌐 翻譯", "trans"), ("💬 白話", "explain"),
                  ("⏺ 錄影", "rec"), ("📌 釘圖", "pin"), ("📋 複製", "copy"), ("✓ 完成", "done")]
MIN_PICK = 10  # 框不到這麼大當成手抖（點一下）


def window_box_under(sel, x, y):
    """框選畫面上 (x, y) 底下那個視窗的範圍（畫布座標，夾在截圖範圍內）；沒記到視窗、沒有視窗或夾完太小就 None"""
    rects = getattr(sel, "snap_rects", None)
    rect = window_at(rects, x + sel.vx, y + sel.vy) if rects else None
    if rect is None:
        return None
    l, t, r, b = rect
    box = (max(0, l - sel.vx), max(0, t - sel.vy), min(sel.full.width, r - sel.vx), min(sel.full.height, b - sel.vy))
    return box if box[2] - box[0] > MIN_PICK and box[3] - box[1] > MIN_PICK else None


# --- 選取範圍的全螢幕遮罩 --------------------------------------------------
class Selector(tk.Toplevel):
    def __init__(self, master, on_done):
        full = ImageGrab.grab(all_screens=True)
        dark = ImageEnhance.Brightness(full).enhance(0.45)
        self.snap_rects = snap_windows()  # 跟畫面同一刻記下各視窗位置，遮罩還沒蓋上去
        self.hover_box = None
        super().__init__(master)
        self.on_done = on_done
        self.vx, self.vy, vw, vh = virtual_screen()
        self.full = full

        self.overrideredirect(True)
        self.attributes("-topmost", True)
        self.geometry(f"{vw}x{vh}+{self.vx}+{self.vy}")
        self.canvas = tk.Canvas(self, width=vw, height=vh, highlightthickness=0,
                                cursor="crosshair", bg="black")
        self.canvas.pack()
        self.bg = ImageTk.PhotoImage(dark)
        self.canvas.create_image(0, 0, image=self.bg, anchor="nw")
        self.covers = windows_above_overlay()
        text = (("拖曳選取錄影範圍" if getattr(master, "rec_next", False) else "拖曳選取截圖範圍")
                + "，或點一下截滑鼠下的視窗　（Esc / 右鍵取消）")
        if self.covers:
            text += f"\n「{self.covers[0][0]}」在最上層、蓋住了框選：按 Enter 直接截它，或從它外面開始拖曳框住它"
        self.hint = self.canvas.create_text(
            vw // 2, 28, fill="white", font=("Microsoft JhengHei UI", 14), justify="center", anchor="n", text=text)

        self.start = None
        self.region = None
        self.crop_img = None
        self.crop_id = self.rect_id = self.size_id = None
        self.confirm = getattr(master, "confirm_next", False)  # ✂ 截圖：框完先調整再選動作；其他按鈕框完直接做
        self.mode = "select"
        self.sel_box = None
        self.bar = self.bar_id = None
        self.handle_ids = []
        self._drag_kind = self._drag_from = self._box_from = None

        self.canvas.bind("<ButtonPress-1>", self.press)
        self.canvas.bind("<B1-Motion>", self.drag)
        self.canvas.bind("<ButtonRelease-1>", self.release)
        self.canvas.bind("<Motion>", self._update_cursor)
        self.canvas.bind("<Double-Button-1>", self._double_click)
        self.bind("<Escape>", lambda e: self.finish(None))
        self.bind("<Return>", lambda e: self.take_cover())
        self.canvas.bind("<Button-3>", lambda e: self.finish(None))
        self.protocol("WM_DELETE_WINDOW", lambda: self.finish(None))
        self.bind("<FocusOut>", self._on_focus_out)
        self.focus_force()
        self.grab_set()

    def box(self, e):
        """拖曳範圍（畫布座標，夾在螢幕範圍內）"""
        x0, y0 = self.start
        vw, vh = self.full.width, self.full.height
        return (max(0, min(x0, e.x)), max(0, min(y0, e.y)),
                min(vw, max(x0, e.x)), min(vh, max(y0, e.y)))

    def press(self, e):
        if getattr(self, "mode", "select") == "adjust":
            kind = hit_test(self.sel_box, e.x, e.y)
            if kind:  # 抓控制點改大小；框內拖曳是畫紅框
                self._drag_kind, self._drag_from, self._box_from = kind, (e.x, e.y), self.sel_box
                self._hide_bar()
                return
            self._leave_adjust()  # 點框外：重新框
        self.start = (e.x, e.y)
        self.canvas.delete(self.hint)
        self.hover_box = window_box_under(self, e.x, e.y)  # 按下去那一點底下的視窗；只點一下（沒拖）就截它

    def drag(self, e):
        if getattr(self, "_drag_kind", None):
            if self._drag_kind == "move":
                self._draw_mark(mark_box(self.sel_box, self._drag_from, (e.x, e.y)))
                return
            self.sel_box = resize_box(self._box_from, self._drag_kind, e.x, e.y, self.full.width, self.full.height)
            self._draw_selection(*self.sel_box)
            self._draw_handles()
            return
        if not self.start:
            return
        self._draw_selection(*self.box(e))

    def _draw_selection(self, x0, y0, x1, y1):
        for i in (self.crop_id, self.rect_id, self.size_id):
            if i:
                self.canvas.delete(i)
        if x1 - x0 > 1 and y1 - y0 > 1:
            self.crop_img = ImageTk.PhotoImage(self.full.crop((x0, y0, x1, y1)))
            self.crop_id = self.canvas.create_image(x0, y0, image=self.crop_img, anchor="nw")
        self.rect_id = self.canvas.create_rectangle(x0, y0, x1, y1, outline="#06C755", width=2)
        # 上面放不下就放下面，上下都貼邊就放框裡面
        # 兩個螢幕高度不同時，有些地方哪個螢幕都看不到：用框所在那個螢幕的上下邊來算
        m = monitor_info_at(self.vx + (x0 + x1) // 2, self.vy + (y0 + y1) // 2).rcMonitor
        top, bottom = m.top - self.vy, m.bottom - self.vy
        ty = y0 - 14 if y0 - top > 24 else y1 + 14 if y1 + 24 < bottom else y0 + 14
        self.size_id = self.canvas.create_text(x0 + 4, ty, anchor="w", fill="white",
                                               font=("Segoe UI", 10), text=f"{x1 - x0} × {y1 - y0}")

    def release(self, e):
        """截字、翻譯、白話、錄影：放開滑鼠就做（省一步）；✂ 截圖：仿 LINE，框完先調整、再選動作（董事長 2026-11-04）"""
        if getattr(self, "_drag_kind", None):
            kind, self._drag_kind = self._drag_kind, None
            if kind == "move":
                mark = mark_box(self.sel_box, self._drag_from, (e.x, e.y))
                if mark[2] - mark[0] > 10 and mark[3] - mark[1] > 10:  # 畫好紅框放開就完成，不用再按（董事長 2026-11-04）
                    self.finish_with_mark(mark)
                    return
                self._draw_mark(None)  # 只是點一下，不算畫框
            self._show_bar()
            return
        if not self.start:
            return
        x0, y0, x1, y1 = self.box(e)
        hover = getattr(self, "hover_box", None)
        if not (x1 - x0 > MIN_PICK and y1 - y0 > MIN_PICK) and hover:
            x0, y0, x1, y1 = hover  # 點一下（沒拖）：截滑鼠下的那個視窗（2026-11-24）
        self.region = (x0 + self.vx, y0 + self.vy, x1 + self.vx, y1 + self.vy)  # 虛擬桌面座標，範圍錄影用
        big_enough = x1 - x0 > MIN_PICK and y1 - y0 > MIN_PICK
        if big_enough and getattr(self, "confirm", False):
            self._enter_adjust((x0, y0, x1, y1))
            return
        # 高縮放螢幕上點一下手會抖幾個像素，太小的框當成取消，不開出極小的編輯視窗
        self.finish(self.full.crop((x0, y0, x1, y1)) if big_enough else None)

    # --- 框完調整（仿 LINE）---
    def _enter_adjust(self, box):
        self.mode, self.sel_box, self.start = "adjust", box, None
        self._draw_selection(*box)
        self._draw_handles()
        self._show_bar()

    def _leave_adjust(self):
        self.mode, self.sel_box = "select", None
        self._hide_bar()
        for i in self.handle_ids + [self.crop_id, self.rect_id, self.size_id]:
            if i:
                self.canvas.delete(i)
        self.handle_ids = []
        self.crop_id = self.rect_id = self.size_id = None

    def _draw_handles(self):
        for i in self.handle_ids:
            self.canvas.delete(i)
        x0, y0, x1, y1 = self.sel_box
        mx, my, r = (x0 + x1) // 2, (y0 + y1) // 2, 6
        points = [(x0, y0), (mx, y0), (x1, y0), (x0, my), (x1, my), (x0, y1), (mx, y1), (x1, y1)]
        self.handle_ids = [self.canvas.create_rectangle(x - r, y - r, x + r, y + r, fill="#3b82f6", outline="white")
                           for x, y in points]

    def _hide_bar(self):
        if self.bar_id:
            self.canvas.delete(self.bar_id)
        if self.bar:
            self.bar.destroy()
        self.bar = self.bar_id = None

    def _show_bar(self):
        self._hide_bar()
        self.bar = tk.Frame(self.canvas, bg="#e8e8e8", bd=1, relief="solid")
        for text, kind in SELECT_ACTIONS:
            label = tk.Label(self.bar, text=text, bg="#e8e8e8", fg="#16a34a" if kind == "done" else "#333333",
                             font=("Microsoft JhengHei UI", 11), padx=8, pady=5, cursor="hand2")
            label.pack(side="left")
            label.bind("<Button-1>", lambda e, k=kind: self.act(k))
            label.bind("<Enter>", lambda e, w=label: w.configure(bg="#cfcfcf"))
            label.bind("<Leave>", lambda e, w=label: w.configure(bg="#e8e8e8"))
        self.bar.update_idletasks()
        x0, y0, x1, y1 = self.sel_box
        # 虛擬桌面有空白區：工具排要留在框所在的螢幕裡。看框的中心，不看滑鼠：拉控制點放開時滑鼠可能在隔壁螢幕
        m = monitor_info_at(self.vx + (x0 + x1) // 2, self.vy + (y0 + y1) // 2).rcMonitor
        bounds = (m.left - self.vx, m.top - self.vy, m.right - self.vx, m.bottom - self.vy)
        x, y = bar_position(self.sel_box, self.bar.winfo_reqwidth(), self.bar.winfo_reqheight(), bounds)
        self.bar_id = self.canvas.create_window(x, y, window=self.bar, anchor="nw")

    def _draw_mark(self, mark):
        if getattr(self, "mark_id", None):
            self.canvas.delete(self.mark_id)
        self.mark_id = self.canvas.create_rectangle(*mark, outline=MARK_COLOR, width=MARK_WIDTH) if mark else None

    def finish_with_mark(self, mark):
        """大範圍＋裡面的紅框，直接變成一張圖，走跟「完成」一樣的流程（複製、照設定存檔）"""
        x0, y0, x1, y1 = self.sel_box
        self.region = (x0 + self.vx, y0 + self.vy, x1 + self.vx, y1 + self.vy)
        box = (mark[0] - x0, mark[1] - y0, mark[2] - x0, mark[3] - y0)
        self.finish(render_ops(self.full.crop((x0, y0, x1, y1)).convert("RGB"),
                               [{"kind": "rect", "box": box, "color": MARK_COLOR, "width": MARK_WIDTH}]))

    def _update_cursor(self, e):
        if getattr(self, "mode", "select") == "adjust":
            self.canvas.configure(cursor=CURSORS.get(hit_test(self.sel_box, e.x, e.y), "crosshair"))
            return
        if getattr(self, "start", None) is not None:
            return  # 正在拖曳：框照拖的範圍畫，不亮視窗
        box = window_box_under(self, e.x, e.y)  # 還沒開始拖：先亮出滑鼠下的視窗
        if box == getattr(self, "hover_box", None):
            return  # 同一個視窗不重畫（每畫一次都要做一張框內的亮圖）
        self.hover_box = box
        if box:
            self._draw_selection(*box)
        else:
            self._clear_hover()

    def _clear_hover(self):
        for i in (self.crop_id, self.rect_id, self.size_id):
            if i:
                self.canvas.delete(i)
        self.crop_id = self.rect_id = self.size_id = None

    def _double_click(self, e):
        if getattr(self, "mode", "select") == "adjust" and hit_test(self.sel_box, e.x, e.y) == "move":
            self.act("done")

    def act(self, kind):
        """工具排的動作：用 Toolbar.done 既有的流程，這裡只決定走哪一條"""
        if kind == "cancel":
            self.finish(None)
            return
        x0, y0, x1, y1 = self.sel_box
        self.region = (x0 + self.vx, y0 + self.vy, x1 + self.vx, y1 + self.vy)
        m = self.master
        if kind == "edit":
            m.edit_next = True
        elif kind == "mosaic":  # 開編輯視窗並選好馬賽克：常常要塗好幾塊，不能塗一塊就結束
            m.edit_next, m.edit_tool_next = True, "mosaic"
        elif kind == "ocr":
            m.ocr_next, m.ocr_show_next = True, True
        elif kind == "trans":
            m.ai_next, m.ai_btn = "翻譯", m.trans_btn
        elif kind == "explain":
            m.ai_next, m.ai_btn = "白話解釋", m.explain_btn
        elif kind == "rec":
            m.rec_next = True
        elif kind == "copy":
            m.copy_only_next = True
        elif kind == "pin":  # 釘在畫面最上層，擺回 self.region 的位置
            m.pin_next = True
        self.finish(self.full.crop((x0, y0, x1, y1)))

    def take_cover(self):
        """Enter：框好時等於按完成；還沒框就直接截蓋在遮罩上面的那個視窗（例如開了最上層顯示的工作管理員）"""
        if getattr(self, "mode", "select") == "adjust":
            self.act("done")
            return
        if not self.covers:
            return
        l, t, r, b = self.covers[0][1]
        x0, y0 = max(0, l - self.vx), max(0, t - self.vy)
        x1, y1 = min(self.full.width, r - self.vx), min(self.full.height, b - self.vy)
        if x1 - x0 <= 10 or y1 - y0 <= 10:
            return
        self.region = (x0 + self.vx, y0 + self.vy, x1 + self.vx, y1 + self.vy)
        self.finish(self.full.crop((x0, y0, x1, y1)))

    def _on_focus_out(self, e):
        if self.winfo_exists():
            self.after(30, self._regain_focus)

    def _regain_focus(self):
        if self.winfo_exists():
            self.attributes("-topmost", True)
            self.lift()
            self.focus_force()
            try:
                self.grab_set()
            except tk.TclError:
                pass

    def finish(self, img):
        self.grab_release()
        self.destroy()
        # 馬上放掉大圖：self.canvas ↔ canvas.master 互相參照，只 destroy 的話整個框選畫面（連同整個桌面截圖、
        # 調暗背景）要等 Python 循環回收才會放，工具列閒著時很久才跑一次，一晚截 18 張堆到 455 MB（踩坑 70）。
        # img 已經在呼叫前從 self.full 裁好，工具列之後只讀 self.region
        self.full = self.bg = self.crop_img = None
        self.canvas = self.bar = None
        self.on_done(img)
