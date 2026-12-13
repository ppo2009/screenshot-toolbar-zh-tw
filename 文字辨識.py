"""文字擷取（從 截圖.pyw 拆出來，2026-11-14 拆檔第 3 批）：用 Windows 內建的文字辨識（不連網、不花錢），
辨識前先把圖處理清楚、辨識後修正常見錯字，以及顯示結果的「文字擷取」視窗。"""
import os
import re
import subprocess
import tempfile
import threading
import tkinter as tk

import clipboard_win  # 剪貼簿文字（不用 Tk 剪貼簿：在這台電腦會當掉）
from PIL import Image, ImageEnhance, ImageOps, ImageStat
from 螢幕視窗 import after_if_alive, dark_title_bar_soon

# 只放英文，Windows PowerShell 5.1 讀沒有 BOM 的檔案才不會出錯
OCR_PS = r"""
param($in, $out, $lang)
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$asTask = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and
    $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' })[0]
function Await($op, $type) { $t = $asTask.MakeGenericMethod($type).Invoke($null, @($op)); $t.Wait(-1) | Out-Null; $t.Result }
[void][Windows.Storage.StorageFile, Windows.Storage, ContentType=WindowsRuntime]
[void][Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType=WindowsRuntime]
[void][Windows.Graphics.Imaging.BitmapDecoder, Windows.Graphics, ContentType=WindowsRuntime]
$file = Await ([Windows.Storage.StorageFile]::GetFileFromPathAsync($in)) ([Windows.Storage.StorageFile])
$stream = Await ($file.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
$dec = Await ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
$bmp = Await ($dec.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
$eng = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage([Windows.Globalization.Language]::new($lang))
if (-not $eng) { $eng = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages() }
$res = Await ($eng.RecognizeAsync($bmp)) ([Windows.Media.Ocr.OcrResult])
$lines = @($res.Lines | ForEach-Object { $_.Text })
[IO.File]::WriteAllLines($out, [string[]]$lines, (New-Object Text.UTF8Encoding $false))
"""
CJK = r"[⺀-鿿　-〿＀-￯]"


def _fix_ocr_line(s):
    """OCR 後修正常見的辨識錯誤（每行呼叫一次）"""
    s = re.sub(r"(?<=\d)\s*[一—－]\s*(?=\d)", "-", s)           # 電話號碼的「-」常被認成「一」
    s = re.sub(rf"(?<={CJK})\s*[-－—]\s*(?={CJK})", "一", s)    # 「下 - 步」→「下一步」
    s = re.sub(r"(?<=\d)\s*[,，]\s*(?=\d{3}(?!\d))", ",", s)    # 「14 , 977」→「14,977」
    s = re.sub(r"(?<=\d) (?=\d,\d{3})", "", s)                   # 「1 8,988」→「18,988」
    s = re.sub(rf"(?<={CJK})\s*,\s*(?={CJK})", "，", s)          # 中文句子裡的逗號用全形
    s = re.sub(rf"(?<={CJK})\s*:\s*", "：", s)                   # 「上一回合 : 13」→「上一回合：13」
    s = re.sub(r"(?<=\d)\s+%", "%", s)                            # 「24 %」→「24%」
    return re.sub(rf"(?<={CJK})\s+(?={CJK})", "", s)             # 「測 試 文 字」→「測試文字」


def _preprocess_for_ocr(img):
    """灰階 → 反白深色背景 → 拉高對比 → 放大 → 銳化，回傳 RGB Image"""
    g = ImageOps.grayscale(img.convert("RGB"))
    if ImageStat.Stat(g).mean[0] < 128:
        g = ImageOps.invert(g)
    g = ImageOps.autocontrast(g, cutoff=1)
    k = max(1.0, min(2.5, 2500 / max(g.size)))
    g = g.resize((int(g.width * k), int(g.height * k)), Image.LANCZOS)
    g = ImageEnhance.Sharpness(g).enhance(2.0)
    return g.convert("RGB")


def ocr_image(img):
    """回傳辨識出的文字（每行一行）；中文字之間多出來的空白會拿掉"""
    img = _preprocess_for_ocr(img)
    with tempfile.TemporaryDirectory() as tmp:
        png, txt, ps = (os.path.join(tmp, n) for n in ("in.png", "out.txt", "ocr.ps1"))
        img.save(png)
        with open(ps, "w", encoding="ascii") as f:
            f.write(OCR_PS)
        subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", ps,
                        png, txt, "zh-Hant-TW"], capture_output=True, timeout=90,
                       creationflags=subprocess.CREATE_NO_WINDOW)
        if not os.path.exists(txt):
            raise RuntimeError("文字辨識沒有結果")
        with open(txt, encoding="utf-8") as f:
            lines = f.read().splitlines()
    return "\n".join(_fix_ocr_line(s) for s in lines).strip()


class TextWindow(tk.Toplevel):
    """顯示辨識出的文字，可以選取、修改、整段複製"""

    def __init__(self, master, text, copied=None, failed=False):
        """failed＝text 是錯誤訊息，不自動複製。由呼叫的人明說，不看開頭猜（「（一）」開頭的是公文條列，踩坑 93）"""
        super().__init__(master)
        self.title("文字擷取")
        self.configure(bg="#2b2b2b")
        self.attributes("-topmost", True)
        box = tk.Text(self, wrap="word", font=("Microsoft JhengHei UI", 12), width=50, height=14,
                      bg="#1e1e1e", fg="#e6e6e6", insertbackground="#e6e6e6", relief="flat", padx=8, pady=8)
        box.pack(fill="both", expand=True, padx=8, pady=(8, 4))
        box.insert("1.0", text or "（沒有辨識到文字）")
        self.box = box
        bar = tk.Frame(self, bg="#2b2b2b")
        bar.pack(fill="x", padx=8, pady=(0, 8))
        self.copy_btn = tk.Button(bar, text="📋 複製全部", command=self.copy_all, font=("Microsoft JhengHei UI", 10))
        self.copy_btn.pack(side="left")
        tk.Button(bar, text="關閉", command=self.destroy, font=("Microsoft JhengHei UI", 10)).pack(side="right")
        self.bind("<Escape>", lambda e: self.destroy())
        dark_title_bar_soon(self)  # 跟系統深色模式、深色畫面一致（2026-12-02）
        self.lift()
        self.focus_force()
        if copied is None:
            if text and not failed:
                self.copy_all()  # 跟 LINE 一樣，辨識完就先複製好；錯誤訊息不放進剪貼簿
        elif copied:  # 呼叫的人已經複製過（「（一）」開頭的正常內容才不會被當成錯誤訊息）
            self.copy_btn.configure(text="✓ 已複製")
            after_if_alive(self.copy_btn, 1500, lambda: self.copy_btn.configure(text="📋 複製全部"))

    def copy_all(self):
        # 不用 Tk 剪貼簿：在這台電腦會當掉；剪貼簿被別的程式佔住時要照實說，不能顯示已複製
        ok = clipboard_win.set_text(self.box.get("1.0", "end-1c"))
        self.copy_btn.configure(text="✓ 已複製" if ok else "✗ 剪貼簿忙碌，再按一次")
        after_if_alive(self.copy_btn, 1500, lambda: self.copy_btn.configure(text="📋 複製全部"))


OCR_FAIL_PREFIX = "（文字辨識失敗："  # 截字靠這個開頭分辨錯誤訊息；不能只看「（」，公文條列常以（一）開頭


def run_ocr_async(widget, img, on_text):
    """在背景辨識，辨識完回到畫面執行緒呼叫 on_text(文字或錯誤訊息)"""
    result = {}

    def work():
        try:
            result["text"] = ocr_image(img)
        except Exception as ex:
            result["text"] = f"{OCR_FAIL_PREFIX}{ex}）"

    def poll():
        if "text" in result:
            on_text(result["text"])
        else:
            widget.after(200, poll)

    threading.Thread(target=work, daemon=True).start()
    widget.after(200, poll)
