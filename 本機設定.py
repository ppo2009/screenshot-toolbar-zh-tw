"""只有這台電腦才有的路徑：金鑰檔、AI 花費帳本、YouTube 筆記資料夾、注音詞表、打字模型、備用 ffmpeg、字幕環境。

寫在旁邊的 本機設定.json（不進版本紀錄，每台電腦自己一份），例如：
    {"金鑰檔": "D:\\\\我的金鑰\\\\.env", "打字模型程式": "D:\\\\llama\\\\llama-server.exe"}
沒寫的項目用 DEFAULTS。本機模型、備用 ffmpeg、字幕環境預設留空，代表這台沒有，那個功能先不開。
設定檔壞掉時用預設值、工具列照常開，並記進 重整紀錄.txt（規格第 13 節第 9 條）。
"""
import json
import os
from types import MappingProxyType

from 工具紀錄 import log as _log

HERE = os.path.dirname(os.path.abspath(__file__))
SETTINGS_FILE = os.path.join(HERE, "本機設定.json")

DEFAULTS = MappingProxyType({
    "金鑰檔": os.path.join(HERE, ".env"),                 # ANTHROPIC_API_KEY=…、GEMINI_API_KEY=…
    "AI花費帳本": os.path.join(HERE, "AI花費帳本.csv"),
    "YouTube筆記資料夾": os.path.join(os.path.expanduser("~"), "Documents", "YouTube筆記"),
    "注音詞表": os.path.join(HERE, "內建詞表.txt"),       # 一行一個詞；沒有就不用詞表判斷
    "打字模型程式": "",      # llama-server.exe
    "打字模型檔": "",        # .gguf 模型檔
    "ffmpeg": "",            # bin\ffmpeg.exe 之外的備用位置
    "字幕Python": "",        # 裝了 faster-whisper 的 python.exe
    "字幕模型資料夾": "",
    "自動發布": "",          # 填「是」＝這台提交後自動推上 GitHub 公開版（自動更新.py，只有開發這台要開）
})


def load(path=SETTINGS_FILE, log=_log):
    """讀設定檔，跟預設值合併；只認 DEFAULTS 裡有的項目，而且要是文字"""
    settings = dict(DEFAULTS)
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except FileNotFoundError:
        return settings
    except (OSError, ValueError) as ex:
        log(f"本機設定.json 讀不到，先用預設路徑：{type(ex).__name__}")
        return settings
    if not isinstance(data, dict):
        log("本機設定.json 格式不對（要是 {\"項目\": \"路徑\"}），先用預設路徑")
        return settings
    for key, value in data.items():
        if key not in DEFAULTS:
            continue
        if isinstance(value, str):
            settings[key] = value
        else:
            log(f"本機設定.json 的「{key}」不是文字，先用預設值")
    return settings


設定 = MappingProxyType(load())
