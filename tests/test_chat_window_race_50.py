"""踩坑 50：AI 看圖對話視窗，分析還沒回來就再切模式（或追問到一半切模式），晚回來的舊結果蓋掉新的"""
import importlib.util
import os
import sys
import threading
import time
import tkinter as tk

import pytest

HERE = os.path.dirname(__file__)
sys.path.insert(0, os.path.join(HERE, '..', 'lib'))
spec = importlib.util.spec_from_file_location("截圖_chat_race_50", os.path.join(HERE, '..', '工具列.py'))
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)


@pytest.fixture
def window(monkeypatch):
    monkeypatch.setattr(mod.claude_ai, "load_api_key", lambda: "k")
    root = tk.Tk()
    root.withdraw()
    win = mod.ChatWindow(root, b"png", "第一次的白話解釋")
    win.withdraw()
    yield win
    root.destroy()


def _pump(win, seconds):
    end = time.time() + seconds
    while time.time() < end:
        win.update()
        time.sleep(0.02)


def _chat_text(win):
    return win._chat.get("1.0", "end")


@pytest.mark.slow
def test_older_mode_result_arriving_late_is_ignored(window, monkeypatch):
    delays = {"翻譯": 0.6, "找錯誤": 0.1}
    monkeypatch.setattr(mod.claude_ai, "describe_image",
                        lambda mode, png, key: time.sleep(delays[mode]) or f"{mode}的結果")
    window._switch_mode("翻譯")
    window._switch_mode("找錯誤")      # 翻譯還沒回來就改切找錯誤
    _pump(window, 1.2)
    text = _chat_text(window)
    assert "找錯誤的結果" in text and "翻譯的結果" not in text   # 修前：晚到的翻譯蓋掉找錯誤
    assert window._messages[-1]["content"] == "找錯誤的結果"
    assert str(window._entry.cget("state")) == "normal"


@pytest.mark.slow
def test_follow_up_reply_from_before_mode_switch_is_ignored(window, monkeypatch):
    gate = threading.Event()
    monkeypatch.setattr(mod.claude_ai, "chat", lambda msgs, key, system="": gate.wait(2) and "舊模式的追問回答")
    monkeypatch.setattr(mod.claude_ai, "describe_image", lambda mode, png, key: f"{mode}的結果")
    window._entry.insert("1.0", "這是什麼？")
    window._send()
    window._switch_mode("翻譯")        # 追問還沒回來就切模式
    _pump(window, 0.5)
    gate.set()
    _pump(window, 0.6)
    text = _chat_text(window)
    assert "翻譯的結果" in text and "舊模式的追問回答" not in text
    assert [m["content"] for m in window._messages if m["role"] == "assistant"] == ["翻譯的結果"]


def test_normal_follow_up_still_works(window, monkeypatch):
    """自我檢查：一般追問照常顯示、記進對話"""
    monkeypatch.setattr(mod.claude_ai, "chat", lambda msgs, key, system="": "回答")
    window._entry.insert("1.0", "問題")
    window._send()
    _pump(window, 0.6)
    assert "回答" in _chat_text(window) and window._messages[-1] == {"role": "assistant", "content": "回答"}
    assert str(window._entry.cget("state")) == "normal"
