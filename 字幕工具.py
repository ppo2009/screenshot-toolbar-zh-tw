# -*- coding: utf-8 -*-
r"""把錄好的影片加上中文字幕：本機語音辨識（不連網、不花錢），產出同名 .srt 和「_字幕.mp4」，原影片不動。

用法（要用裝了 faster-whisper 的 Python，截圖工具列錄完會自動叫它）：
    python 字幕工具.py 影片.mp4 --ffmpeg ffmpeg.exe --模型 模型快取資料夾
最後一行印出 JSON：{"狀態": "完成"|"沒有語音"|"失敗", ...}
"""
import argparse
import ctypes
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from ctypes import wintypes

字幕字高比例 = 16 / 288  # 字幕字體佔畫面高度的比例（libass 預設畫面高 288）
燒字幕時限 = 2 * 3600  # 秒；比 錄影.py 的 SUBTITLE_TIMEOUT 短，逾時才由這裡收掉 ffmpeg，不會留在背景一直跑
斷句符號 = "，。！？、；：,.!?;: "
# 語音辨識在安靜片段常會憑空生出的句子（訓練資料裡的影片片尾），還有提示詞本身
幻覺句 = ("字幕由", "字幕提供", "中文字幕志願者", "Amara", "請不吝", "點贊", "打賞支持", "明鏡與點點", "以下是繁體中文")
# Windows 內建簡轉繁比較保守，一字多義的字（后、里、于…）不會動，這些常見詞自己補；「臺」改回台灣常用的「台」
轉換補正 = {
    "這里": "這裡", "那里": "那裡", "哪里": "哪裡", "心里": "心裡",
    "之后": "之後", "然后": "然後", "以后": "以後", "最后": "最後", "前后": "前後",
    "于是": "於是", "對于": "對於", "關于": "關於", "由于": "由於", "至于": "至於", "終于": "終於", "屬于": "屬於",
    "干凈": "乾淨", "干嘛": "幹嘛",
    "軟件": "軟體", "硬件": "硬體", "臺": "台",
}
# 會跨詞誤改的要看前後字（踩坑 38、54）：「唯一只有」不是「一隻」、「帶頭發起」不是「頭髮」、「皇后面前」不是「後面」、
# 「電視頻道」不是「影片」、「方面條件」不是「麵條」、「皇后來了」不是「後來」
后是人 = "皇太王天影歌"  # 皇后、太后、天后、影后……後面接「來」「面」時，「后」是人不是「之後」
轉換補正_看前後 = [
    (re.compile(r"(?<![唯第統單同萬])一只(?![有是能要好不會在])"), "一隻"),
    (re.compile(r"頭發(?![起言表布動出展明現生行揮放送給現])"), "頭髮"),
    (re.compile(r"(?<!電)視頻(?!道)"), "影片"),
    (re.compile(r"面條(?![件例款約文目理])"), "麵條"),
    (re.compile(rf"(?<![{后是人}])后來"), "後來"),
    (re.compile(r"(?<!公)里面"), "裡面"),
]


def 轉繁體(文字):
    函式 = ctypes.windll.kernel32.LCMapStringEx
    函式.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.LPCWSTR, ctypes.c_int, wintypes.LPWSTR, ctypes.c_int,
                   ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p]
    # 長度要給 UTF-16 單位數，不是 Python 的字數：表情符號、𠮷 這類字佔 2 個，給字數的話句尾會被吃掉（踩坑 38）
    單位數 = len(文字.encode("utf-16-le")) // 2
    緩衝 = ctypes.create_unicode_buffer(單位數 * 2 + 1)
    長度 = 函式("zh-TW", 0x04000000, 文字, 單位數, 緩衝, len(緩衝), None, None, None)  # LCMAP_TRADITIONAL_CHINESE
    結果 = ctypes.wstring_at(緩衝, 長度) if 長度 else 文字
    for 舊, 新 in 轉換補正.items():
        結果 = 結果.replace(舊, 新)
    for 規則, 新 in 轉換補正_看前後:
        結果 = 規則.sub(新, 結果)
    結果 = re.sub(rf"(?<![{后是人}])后面", "後面", 結果)
    return re.sub(r"(?<!\d),|,(?!\d)", "，", 結果)  # 辨識常給半形逗號；1,000 這種數字不動


def 是幻覺(文字):
    return any(句 in 文字 for 句 in 幻覺句)


def 每行字數(寬, 高):
    """一行放得下幾個中文字：字高跟著畫面高度，所以寬高比決定字數；留 10% 邊界"""
    return max(6, min(40, int(寬 * 0.9 / (高 * 字幕字高比例))))


def 切段(文字, 起, 迄, 上限):
    """太長的一句切成多條、每條一行，優先切在標點；時間照字數比例分配"""
    文字 = 文字.strip()
    片段 = []
    剩下 = 文字
    while len(剩下) > 上限:
        切點 = max(剩下.rfind(符號, 0, 上限) for 符號 in 斷句符號) + 1
        if 切點 <= 上限 // 2:
            切點 = 上限
        片段.append(剩下[:切點].strip())
        剩下 = 剩下[切點:].strip()
    if 剩下:
        片段.append(剩下)
    總字數 = sum(len(p) for p in 片段) or 1
    結果, 目前 = [], 起
    for p in 片段:
        結束 = 目前 + (迄 - 起) * len(p) / 總字數
        結果.append((目前, 結束, p))
        目前 = 結束
    return 結果


def 時間字串(秒):
    毫秒 = int(round(max(秒, 0) * 1000))
    return f"{毫秒 // 3600000:02d}:{毫秒 // 60000 % 60:02d}:{毫秒 // 1000 % 60:02d},{毫秒 % 1000:03d}"


def 組SRT(條目):
    return "".join(f"{i}\n{時間字串(起)} --> {時間字串(迄)}\n{字}\n\n" for i, (起, 迄, 字) in enumerate(條目, 1))


PROBE_TIMEOUT = 60  # 只是讀檔頭；卡住的話整個加字幕會一直掛著


def 影片大小(ffmpeg, 影片, run=subprocess.run):
    r = run([ffmpeg, "-hide_banner", "-i", 影片], capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=PROBE_TIMEOUT, creationflags=subprocess.CREATE_NO_WINDOW)
    m = re.search(r"Video:.*?(\d{2,5})x(\d{2,5})", r.stderr or "")
    return (int(m.group(1)), int(m.group(2))) if m else (1920, 1080)


def 有聲音(ffmpeg, 影片, run=subprocess.run):
    """抓不到電腦聲音、也沒有麥克風時，存下來的影片沒有音軌；直接拿去辨識會出錯，其實只是沒有語音"""
    r = run([ffmpeg, "-hide_banner", "-i", 影片], capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=PROBE_TIMEOUT, creationflags=subprocess.CREATE_NO_WINDOW)
    if "Audio:" not in (r.stderr or "") and "Video:" not in (r.stderr or ""):
        raise RuntimeError("影片打不開")  # 連畫面都讀不到，不能說成沒有語音
    return "Audio:" in r.stderr


def 燒字幕指令(ffmpeg, 影片, srt名, 輸出, 編碼器):
    濾鏡 = (f"subtitles={srt名}:fontsdir='C\\:/Windows/Fonts':force_style='FontName=Microsoft JhengHei,"
          f"FontSize={round(字幕字高比例 * 288)},Outline=2,Shadow=0,MarginV=14'")
    品質 = ["-preset", "p5", "-cq", "23"] if 編碼器 == "h264_nvenc" else ["-preset", "veryfast", "-crf", "20"]
    return [ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-i", 影片, "-vf", 濾鏡, "-c:v", 編碼器, *品質,
            "-pix_fmt", "yuv420p", "-c:a", "copy", 輸出]


def 燒字幕(ffmpeg, 影片, srt路徑, 輸出, run=subprocess.run):
    """字幕濾鏡對路徑裡的中文、冒號、空白很挑，所以字幕檔先複製成暫存資料夾裡的簡單檔名，在那裡執行"""
    with tempfile.TemporaryDirectory(prefix="截圖工具字幕_") as 暫存:
        shutil.copyfile(srt路徑, os.path.join(暫存, "sub.srt"))
        最後錯誤 = b""
        for 編碼器 in ("h264_nvenc", "libx264"):  # 沒有 NVIDIA 顯卡（筆電）就退回一般編碼
            try:
                r = run(燒字幕指令(ffmpeg, 影片, "sub.srt", 輸出, 編碼器), cwd=暫存, capture_output=True,
                        creationflags=subprocess.CREATE_NO_WINDOW, timeout=燒字幕時限)
            except subprocess.TimeoutExpired:
                最後錯誤 = "ffmpeg 太久沒做完".encode()
                break
            if r.returncode == 0:
                return
            最後錯誤 = r.stderr or b""
    if os.path.exists(輸出):
        os.remove(輸出)  # 程式自己剛產生的半成品，留著會被當成做好的影片
    raise RuntimeError(f"字幕燒進影片失敗：{最後錯誤[-300:]!r}")


def 辨識(影片, 模型資料夾, 上限):
    from faster_whisper import WhisperModel

    模型 = WhisperModel("small", device="cpu", compute_type="int8", cpu_threads=max(2, (os.cpu_count() or 4) // 2),
                      download_root=模型資料夾, local_files_only=True)
    段落, 資訊 = 模型.transcribe(影片, beam_size=5, vad_filter=True, condition_on_previous_text=False,
                            initial_prompt="以下是繁體中文的字幕。")
    中文 = 資訊.language in ("zh", "yue")
    條目 = []
    for 段 in 段落:
        文字 = 轉繁體(段.text) if 中文 else 段.text
        if 文字.strip() and not 是幻覺(文字):
            條目.extend(切段(文字, 段.start, 段.end, 上限))
    return 條目, 資訊.language


def 主程式(參數=None):
    p = argparse.ArgumentParser()
    p.add_argument("影片")
    p.add_argument("--ffmpeg", required=True)
    p.add_argument("--模型", required=True)
    a = p.parse_args(參數)
    a.影片 = os.path.abspath(a.影片)  # 燒字幕是在暫存資料夾裡執行 ffmpeg，相對路徑到那裡就找不到
    if os.path.isfile(a.ffmpeg):  # 只寫「ffmpeg」（靠 PATH 找）的不能動
        a.ffmpeg = os.path.abspath(a.ffmpeg)
    根, _ = os.path.splitext(a.影片)
    try:
        寬, 高 = 影片大小(a.ffmpeg, a.影片)
        if not 有聲音(a.ffmpeg, a.影片):
            print(json.dumps({"狀態": "沒有語音", "語言": ""}, ensure_ascii=False))
            return 0
        條目, 語言 = 辨識(a.影片, a.模型, 每行字數(寬, 高))
        if not 條目:
            print(json.dumps({"狀態": "沒有語音", "語言": 語言}, ensure_ascii=False))
            return 0
        srt = 根 + ".srt"
        with open(srt, "w", encoding="utf-8-sig") as f:  # 加 BOM，Windows 的播放器才不會把中文認錯編碼
            f.write(組SRT(條目))
        輸出 = 根 + "_字幕.mp4"
        燒字幕(a.ffmpeg, a.影片, srt, 輸出)
        print(json.dumps({"狀態": "完成", "語言": 語言, "條數": len(條目), "字幕檔": srt, "影片": 輸出}, ensure_ascii=False))
        return 0
    except Exception as e:
        print(json.dumps({"狀態": "失敗", "錯誤": repr(e)[-500:]}, ensure_ascii=False))
        return 1


if __name__ == "__main__":
    sys.exit(主程式())
