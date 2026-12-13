"""文字修正其他功能的 BUG（董事長 2026-11-04：繼續查 BUG）"""
import importlib.util
import os
import queue
import sys
import threading
import time
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

HERE = os.path.join(os.path.dirname(__file__), '..')
sys.path[:0] = [HERE, os.path.join(HERE, 'lib')]
spec = importlib.util.spec_from_file_location("文字修正_bugs", os.path.join(HERE, '文字修正.pyw'))
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)
import inplace_polish  # noqa: E402
import 打字校對 as q  # noqa: E402


def real_rules():
    if not os.path.exists(mod.DICT_FILE):
        pytest.skip("這台還沒有自己的修正詞庫（新電腦第一次開工具列才會建）；範例詞庫由 test_first_run_dict 測")
    return mod.load_dict()


# --- Ctrl+C 自動修正不能把對的字改錯 ---

def test_copy_correct_does_not_break_correct_words():
    sure = q.sure_rules(real_rules())
    for sentence in ("我正在做這件事", "這是正式的文件", "他身體不適", "行政部會首長", "他在說話", "他指著螢幕"):
        assert mod.apply_all(sentence, mod.find_corrections(sentence, sure)) == sentence


def test_copy_correct_still_fixes_sure_typos():
    sure = q.sure_rules(real_rules())
    assert mod.apply_all("我以經好了", mod.find_corrections("我以經好了", sure)) == "我已經好了"


# --- 剪貼簿監看 ---

def make_watcher(seq, text="我以經好了", rules=None):
    w = mod.ClipboardWatcher(lambda: rules if rules is not None else {"以經": "已經"}, Mock(), Mock(), get_seq=lambda: seq[0])
    w.read_count = 0

    def read():
        w.read_count += 1
        return text
    w._read_clipboard = read
    w._write_clipboard = Mock(return_value=True)
    return w


def run_once(w):
    w._stop.clear()
    thread = threading.Thread(target=w._run, daemon=True)
    thread.start()
    time.sleep(0.05)
    w._stop.set()
    thread.join(2)


def test_clipboard_not_opened_when_unchanged():
    """每 0.4 秒開剪貼簿會害別的程式複製失敗"""
    seq = [5]
    w = make_watcher(seq)
    w._seq = 5
    run_once(w)
    assert w.read_count == 0


def test_existing_clipboard_is_not_touched_at_start():
    seq = [5]
    w = make_watcher(seq)
    w.start()
    time.sleep(0.05)
    w.stop()
    w._thread.join(2)
    w._write_clipboard.assert_not_called()


def test_new_copy_is_corrected():
    seq = [5]
    w = make_watcher(seq)
    w._seq = 4
    run_once(w)
    w._write_clipboard.assert_called_once_with("我已經好了")


def test_quick_off_on_does_not_raise():
    seq = [5]
    w = make_watcher(seq)
    w.start()
    w.stop()
    w.start()  # 舊版這裡丟 RuntimeError，開關顯示就錯了
    assert w._thread.is_alive()
    w.stop()
    w._thread.join(2)


def test_confirmed_text_is_not_corrected_again(monkeypatch):
    """手動視窗特地略過的字，複製後不能被自動修正改掉"""
    seq = [5]
    w = make_watcher(seq, text="我以經好了")
    w._seq = 4
    monkeypatch.setattr(mod.clipboard_win, "set_text", lambda t: True)
    assert mod.copy_final_text("我以經好了", w) is True  # 監看器由呼叫的人交進來（2026-11-15）
    run_once(w)
    w._write_clipboard.assert_not_called()


# --- 詞庫 ---

def test_parse_reports_lines_without_tab():
    rules, bad = mod.parse_dict_lines("甲\t乙\n丙 丁\n\n戊\t\n")
    assert rules == {"甲": "乙"} and bad == ["丙 丁", "戊"]


def test_rules_reload_when_file_changes(tmp_path, monkeypatch):
    path = tmp_path / "詞庫.json"
    path.write_text('{"甲": "乙"}', encoding="utf-8-sig")
    monkeypatch.setattr(mod, "DICT_FILE", str(path))
    tb = SimpleNamespace(_rules={}, _rules_time=None)
    assert mod.TextPanel._current_rules(tb) == {"甲": "乙"}
    path.write_text('{"丙": "丁"}', encoding="utf-8-sig")
    os.utime(path, (time.time() + 10, time.time() + 10))
    assert mod.TextPanel._current_rules(tb) == {"丙": "丁"}


def test_missing_dict_keeps_current_rules(tmp_path, monkeypatch):
    monkeypatch.setattr(mod, "DICT_FILE", str(tmp_path / "沒有.json"))
    tb = SimpleNamespace(_rules={"甲": "乙"}, _rules_time=1)
    assert mod.TextPanel._current_rules(tb) == {"甲": "乙"}


# --- 背景訊息不能停擺 ---

def poll_toolbar():
    tb = SimpleNamespace(_notify_q=queue.Queue(), _ui_q=queue.Queue(), after=Mock(), report_callback_exception=Mock())
    tb._drain = lambda q_, h: mod.TextPanel._drain(tb, q_, h)
    tb._poll_notify = "下一輪"
    return tb


def test_failed_callback_does_not_stop_later_ones():
    tb = poll_toolbar()
    done = []
    tb._ui_q.put(Mock(side_effect=RuntimeError("壞了")))
    tb._ui_q.put(lambda: done.append(1))
    mod.TextPanel._poll_notify(tb)
    assert done == [1]
    tb.report_callback_exception.assert_called_once()
    tb.after.assert_called_once_with(300, "下一輪")


def test_failed_toast_does_not_stop_polling(monkeypatch):
    tb = poll_toolbar()
    done = []
    monkeypatch.setattr(mod, "Toast", Mock(side_effect=RuntimeError("視窗開不起來")))
    tb._notify_q.put("提示")
    tb._ui_q.put(lambda: done.append(1))
    mod.TextPanel._poll_notify(tb)
    assert done == [1]


def test_youtube_note_save_failure_keeps_result(monkeypatch):
    done = []

    class Thread:
        def __init__(self, target, daemon, name=None):
            self.target = target

        def start(self):
            self.target()
    monkeypatch.setattr(mod.threading, "Thread", Thread)
    monkeypatch.setattr(mod.clipboard_win, "get_text", lambda: "https://www.youtube.com/watch?v=abcdefghijk")
    monkeypatch.setattr(mod.yt_digest, "load_gemini_key", lambda: "假")
    monkeypatch.setattr(mod.yt_digest, "digest", lambda url, key: ("重點內容", "模型"))
    monkeypatch.setattr(mod.yt_digest, "save_note", Mock(side_effect=OSError("硬碟滿了")))
    tb = SimpleNamespace(_ai_busy=False, ai_btn=Mock(), _ui_q=SimpleNamespace(put=lambda f: f()),
                         _youtube_done=lambda url, text, path, err: done.append((text, path, err)))
    mod.TextPanel.youtube_digest(tb)
    assert done == [("重點內容", None, None)]


# --- 原地處理：等 AI 時內容動過就不能貼 ---

class Deps:
    def __init__(self, typed_while_waiting=False):
        self.box, self.clip, self._seq = "原文", "舊", 0
        self.selected = False
        self.sent = []
        self.typed = typed_while_waiting
        self.ai_called = False

    def keys_free(self):
        return self.wait_release()

    def wait_release(self):
        return True

    def foreground(self):
        return 1

    def seq(self):
        return self._seq

    def get_text(self):
        return self.clip

    def set_text(self, t):
        self.clip, self._seq = t, self._seq + 1
        return True

    def sleep(self, s):
        pass

    def send(self, letter):
        self.sent.append(letter)
        if letter == "A":
            self.selected = True
        elif letter == "C" and self.selected:
            self.clip, self._seq = self.box, self._seq + 1
        elif letter == "V":
            self.box = self.clip if self.selected else self.box + self.clip


def test_paste_when_selection_intact():
    d = Deps()
    status, _ = inplace_polish.run("潤稿", lambda m, t: "改好", d)
    assert status == "replaced" and d.box == "改好"


@pytest.mark.slow
def test_no_duplicate_paste_when_user_typed_during_ai():
    d = Deps()

    def rewrite(mode, text):
        d.selected = False  # 使用者又打字，反白沒了
        d.box += "又打的字"
        return "改好"
    status, _ = inplace_polish.run("潤稿", rewrite, d)
    assert status == "clipboard" and "V" not in d.sent
    assert d.box == "原文又打的字" and d.clip == "改好"
