"""把截圖釘在畫面最上層（2026-11-24，學 Snow Shot 的釘圖）：框完按「📌 釘圖」，截圖變成一張浮在最上層的小圖，
擺在原本截的位置。例如邊看規格圖邊打字，不用一直切視窗。

操作：拖曳移動、滾輪縮放（20%～400%）、右鍵選單（複製、另存、原始大小、關閉）、雙擊或 Esc 關掉。
關掉就放掉圖（跟框選畫面一樣，不等 Python 循環回收，踩坑 70）。"""
import os
import tkinter as tk
from datetime import datetime
from tkinter import filedialog, messagebox

from PIL import Image, ImageTk
from 工具紀錄 import log

MIN_SCALE, MAX_SCALE, ZOOM_STEP = 0.2, 4.0, 1.1
BORDER, BORDER_COLOR = 2, "#06C755"  # 綠邊框：看得出是釘上去的圖，不是真的視窗


def next_scale(scale, wheel_delta):
    """滾輪往上放大 10%、往下縮小，夾在 20%～400%"""
    k = ZOOM_STEP if wheel_delta > 0 else 1 / ZOOM_STEP
    return max(MIN_SCALE, min(MAX_SCALE, round(scale * k, 3)))


def scaled_size(size, scale):
    return max(1, round(size[0] * scale)), max(1, round(size[1] * scale))


class PinWindow(tk.Toplevel):
    def __init__(self, master, img, pos, copy=None, save_dir=None, focus=True):
        """pos：圖的左上角（虛擬桌面實體像素）；copy(圖)：右鍵「複製」用；focus=False 給測試用，不搶前景"""
        super().__init__(master)
        self.img = img.convert("RGB")
        self.scale = 1.0
        self.photo = None
        self._copy, self._save_dir = copy, save_dir
        self._drag_from = None
        self.protocol("WM_DELETE_WINDOW", self.close)  # Alt+F4 也要走 close()，圖才會馬上放掉

        self.overrideredirect(True)
        self.attributes("-topmost", True)
        self.configure(bg=BORDER_COLOR)
        self.label = tk.Label(self, bd=0, highlightthickness=0, cursor="fleur")
        self.label.pack(padx=BORDER, pady=BORDER)
        self._show()
        self.geometry(f"+{pos[0] - BORDER}+{pos[1] - BORDER}")  # 圖疊回原本截的地方

        self.menu = tk.Menu(self, tearoff=0, font=("Microsoft JhengHei UI", 11))
        self.menu.add_command(label="📋 複製", command=self._copy_image)
        self.menu.add_command(label="💾 另存…", command=self.save_as)
        self.menu.add_command(label="🔍 原始大小", command=self._reset_zoom)
        self.menu.add_separator()
        self.menu.add_command(label="✕ 關閉", command=self.close)

        self.label.bind("<ButtonPress-1>", self._press)
        self.label.bind("<B1-Motion>", self._drag)
        self.label.bind("<Double-Button-1>", lambda e: self.close())
        self.label.bind("<Button-3>", lambda e: self.menu.tk_popup(e.x_root, e.y_root))
        self.bind("<MouseWheel>", self._zoom)
        self.bind("<Escape>", lambda e: self.close())
        if focus:  # 剛釘上去就能直接滾輪縮放、按 Esc 關掉
            self.focus_force()

    def _show(self):
        size = scaled_size(self.img.size, self.scale)
        shown = self.img if size == self.img.size else self.img.resize(size, Image.LANCZOS)
        self.photo = ImageTk.PhotoImage(shown)
        self.label.configure(image=self.photo)

    def _press(self, e):
        self._drag_from = (e.x_root, e.y_root, self.winfo_x(), self.winfo_y())
        self.focus_force()  # 點過之後滾輪、Esc 才會送到這張圖

    def _drag(self, e):
        if not self._drag_from:
            return
        x0, y0, wx, wy = self._drag_from
        self.geometry(f"+{wx + e.x_root - x0}+{wy + e.y_root - y0}")

    def _zoom(self, e):
        scale = next_scale(self.scale, e.delta)
        if scale != self.scale:
            self.scale = scale
            self._show()  # 左上角不動，往右下長大或縮小

    def _reset_zoom(self):
        self.scale = 1.0
        self._show()

    def _copy_image(self):
        if self._copy:
            self._copy(self.img)  # 複製原圖，不是縮放後的

    def save_as(self):
        folder = self._save_dir or os.path.join(os.path.expanduser("~"), "Pictures", "截圖")
        try:
            os.makedirs(folder, exist_ok=True)
        except OSError as ex:  # 預設資料夾建不起來，還是可以自己選別的地方
            log(f"截圖資料夾建不起來：{ex!r}")
        path = filedialog.asksaveasfilename(parent=self, initialdir=folder, defaultextension=".png",
                                            initialfile=datetime.now().strftime("釘圖_%Y%m%d_%H%M%S.png"),
                                            filetypes=[("PNG 圖片", "*.png"), ("JPG 圖片", "*.jpg")])
        if not path:
            return
        try:
            self.img.save(path)
        except (OSError, ValueError) as ex:  # 資料夾不見、硬碟滿、沒權限、副檔名認不得（審查 2026-11-24）
            log(f"釘圖另存失敗：{path}：{ex!r}")
            messagebox.showerror(parent=self, title="釘圖", message=f"另存失敗，圖沒有存起來：\n{path}\n\n原因：{ex}")

    def close(self):
        self.destroy()
        # 馬上放掉圖：self.label ↔ label.master 互相參照，不拆開的話要等循環回收才會放（踩坑 70）
        self.img = self.photo = None
        self.label = self.menu = None
