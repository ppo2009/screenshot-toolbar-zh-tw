"""工具列的一般紀錄（重整、錄影、字幕、錯誤…）寫進 重整紀錄.txt。從 截圖.pyw 拆出來（2026-11-14），錄影.py 也要用。
測試不能寫進真的紀錄檔：tests 的 conftest.py 會把 LOG_FILE 換成暫存資料夾。"""
import os
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
LOG_FILE = os.path.join(HERE, "重整紀錄.txt")


def log(text):
    try:
        with open(LOG_FILE, "a", encoding="utf-8") as f:
            f.write(datetime.now().strftime("%m/%d %H:%M:%S ") + text + "\n")
    except OSError:
        pass
