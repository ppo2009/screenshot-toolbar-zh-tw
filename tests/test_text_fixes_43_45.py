"""踩坑 43～45（2026-11-11 子任務審查找到，董事長：「第2、3、4條都修掉，每條先確認原因再修」）
43. 詞庫管理視窗開著時，背景錯字學習補進的新詞，按儲存就被整份蓋掉
44. 程式回應複製太慢（超過 0.6 秒），晚到的 Ctrl+C 把放好的 AI 結果蓋回原文
45. 在終端機按原地潤稿，Ctrl+C 變成「中斷」：放棄打到一半的指令、中斷正在跑的程式
"""
import importlib.util
import json
import os
import sys
import threading
import time
import tkinter as tk
from unittest.mock import Mock

import pytest

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
import inplace_polish  # noqa: E402
import keys_win  # noqa: E402

spec = importlib.util.spec_from_file_location("文字修正_43", os.path.join(HERE, "文字修正.pyw"))
text_mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(text_mod)


# --- 43. 詞庫 ---
@pytest.fixture
def dict_file(tmp_path, monkeypatch):
    path = tmp_path / "修正詞庫.json"
    monkeypatch.setattr(text_mod, "DICT_FILE", str(path))
    return path


def _write(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8-sig")


def _read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def test_words_learned_while_window_open_are_kept(dict_file):
    _write(dict_file, {"_說明": "x", "以經": "已經"})
    opened = text_mod.load_dict()                       # 開視窗那一刻
    _write(dict_file, {"_說明": "x", "以經": "已經", "會錢": "匯錢"})  # 視窗開著時錯字學習補了一條
    saved = text_mod.save_dict({**opened, "在見": "再見"}, original=opened)
    assert _read(dict_file) == {"_說明": "x", "以經": "已經", "會錢": "匯錢", "在見": "再見"}  # 修前：會錢不見
    assert saved == {"以經": "已經", "會錢": "匯錢", "在見": "再見"}


def test_deleting_and_editing_in_window_still_apply(dict_file):
    _write(dict_file, {"以經": "已經", "在見": "再見"})
    opened = text_mod.load_dict()
    _write(dict_file, {"以經": "已經", "在見": "再見", "會錢": "匯錢"})
    text_mod.save_dict({"以經": "已經了"}, original=opened)   # 刪掉「在見」、改「以經」
    assert _read(dict_file) == {"以經": "已經了", "會錢": "匯錢"}


def test_unreadable_dict_is_not_overwritten(dict_file):
    dict_file.write_text("{壞掉", encoding="utf-8")
    assert text_mod.save_dict({"a": "b"}, original={}) is None
    assert dict_file.read_text(encoding="utf-8") == "{壞掉"


def test_dict_editor_save_merges_and_reports_saved(dict_file):
    """詞庫管理視窗的「💾 儲存」整條走一次"""
    _write(dict_file, {"以經": "已經"})
    editor = object.__new__(text_mod.DictEditor)
    editor.rules = text_mod.load_dict()
    editor.box = Mock(get=lambda a, b: "以經\t已經\n在見\t再見\n")
    editor.on_save, editor.destroy = Mock(), Mock()
    _write(dict_file, {"以經": "已經", "會錢": "匯錢"})
    text_mod.DictEditor._save(editor)
    assert _read(dict_file) == {"以經": "已經", "會錢": "匯錢", "在見": "再見"}
    editor.on_save.assert_called_once_with({"以經": "已經", "會錢": "匯錢", "在見": "再見"})
    editor.destroy.assert_called_once_with()


def test_both_writers_use_different_temp_files():
    """詞庫視窗（主執行緒）和錯字學習（背景執行緒）不能共用同一個暫存檔"""
    for name in ("文字修正.pyw", "錯字學習.py"):
        src = open(os.path.join(HERE, name), encoding="utf-8").read()
        assert 'ict_file + ".tmp"' not in src and 'DICT_FILE + ".tmp"' not in src
        assert "threading.get_ident()" in src


# --- 44. 複製太慢 ---
class SlowApp:
    """回應 Ctrl+C 要 0.9 秒的程式（大份 Word、遠端桌面）；使用者有反白"""

    def __init__(self):
        self.clip, self.seqn, self.sel, self.pasted, self.sent = "舊剪貼簿", 1, "使用者選的字", None, []
        self._lock = threading.Lock()

    def keys_free(self):
        return self.wait_release()

    def wait_release(self):
        return True

    def foreground(self):
        return 1

    def seq(self):
        return self.seqn

    def get_text(self):
        return self.clip

    def set_text(self, t):
        with self._lock:
            self.clip, self.seqn = t, self.seqn + 1
        return True

    def sleep(self, s):
        time.sleep(s)

    def send(self, k):
        self.sent.append(k)
        if k == "C":
            sel = self.sel

            def late():
                time.sleep(0.9)
                with self._lock:
                    self.clip, self.seqn = sel, self.seqn + 1
            threading.Thread(target=late, daemon=True).start()
        elif k == "A":
            self.sel = "整份文件全部的字"
        elif k == "V":
            self.pasted = self.clip


@pytest.mark.slow
def test_late_copy_does_not_overwrite_ai_result():
    app = SlowApp()
    status, _ = inplace_polish.run("潤稿", lambda m, t: "AI結果", app)
    time.sleep(1.2)  # 等所有晚到的複製都落地
    assert app.clip == "AI結果"  # 修前：晚到的複製把剪貼簿蓋回「整份文件全部的字」
    if status == "replaced":
        assert app.pasted == "AI結果"


def test_normal_paste_is_not_slowed_down():
    """自我檢查：正常的程式（複製馬上回來、直接貼上）不能因為這個修正多等"""
    class Fast(SlowApp):
        def send(self, k):
            self.sent.append(k)
            if k == "C":
                self.set_text(self.sel)
            elif k == "V":
                self.pasted = self.clip
    app = Fast()
    started = time.time()
    status, _ = inplace_polish.run("潤稿", lambda m, t: "AI結果", app)
    assert status == "replaced" and app.pasted == "AI結果"
    assert time.time() - started < 1.0


def test_paste_path_reputs_result_if_replaced_just_before_paste():
    """貼上前剛好被晚到的複製換掉：要先放回結果再貼"""
    class Racy(SlowApp):
        def __init__(self):
            super().__init__()
            self.copies = 0

        def send(self, k):
            self.sent.append(k)
            if k == "C":
                self.copies += 1
                self.set_text(self.sel)
            elif k == "V":
                self.pasted = self.clip

        def set_text(self, t):
            ok = super().set_text(t)
            if t == "AI結果" and self.copies == 2 and not getattr(self, "raced", False):
                self.raced = True
                super().set_text(self.sel)  # 放好結果的瞬間，前面的複製晚到
            return ok
    app = Racy()
    status, _ = inplace_polish.run("潤稿", lambda m, t: "AI結果", app)
    assert status == "replaced" and app.pasted == "AI結果"


class VaryingApp(SlowApp):
    """每次 Ctrl+C 回應時間不同；記下按鍵與落地順序（真的程式照順序處理：排在 Ctrl+V 前面的複製會先做）"""

    def __init__(self, delays, sel="整份文件全部的字"):
        super().__init__()
        self.delays, self.sel, self.order = list(delays), sel, []

    def send(self, k):
        self.sent.append(k)
        self.order.append(k)
        if k == "C":
            sel, d = self.sel, self.delays.pop(0)

            def late():
                time.sleep(d)
                with self._lock:
                    self.clip, self.seqn = sel, self.seqn + 1
                    self.order.append("C落地")
            threading.Thread(target=late, daemon=True).start()
        elif k == "V":
            self.pasted = self.clip


@pytest.mark.slow
@pytest.mark.parametrize("delays", [[0.9, 0.5, 0.5], [0.9, 0.9, 0.9]])
def test_pending_copy_is_not_mistaken_for_recheck(delays):
    """Argon 審查：前一次還沒回來的複製被當成「再確認」的回應，誤判反白還在而貼上；
    之後那次複製才落地，剪貼簿（和真的程式貼出來的）變回原文"""
    app = VaryingApp(delays)
    status, _ = inplace_polish.run("潤稿", lambda m, t: "AI結果", app)
    time.sleep(1.2)
    assert app.clip == "AI結果"
    if status == "replaced":  # 有貼上的話，送 Ctrl+V 前所有複製都要已經落地
        assert app.order.count("C落地") == app.order[:app.order.index("V")].count("C落地") == app.sent.count("C")


def test_switching_window_with_normal_app_is_not_delayed():
    """Argon 審查：正常的程式（第一次就複製到）切到別的視窗，沒有在路上的複製，不能多等 2 秒、也不能蓋掉人自己複製的"""
    class Fast(SlowApp):
        def send(self, k):
            self.sent.append(k)
            if k == "C":
                self.set_text(self.sel)

        def foreground(self):
            return 2 if self.sent else 1
    app = Fast()
    started = time.time()
    status, _ = inplace_polish.run("潤稿", lambda m, t: "AI結果", app)
    assert status == "clipboard" and app.clip == "AI結果"
    assert time.time() - started < 1.0  # 修前：2 秒


# --- 45. 終端機 ---
def test_terminal_gets_no_keys_at_all():
    deps = SlowApp()
    deps.is_terminal = lambda window: True
    status, message = inplace_polish.run("潤稿", lambda m, t: pytest.fail("不該送 AI"), deps)
    assert status == "error" and "命令列" in message
    assert deps.sent == []  # 一個 Ctrl+C 都不能送


@pytest.mark.parametrize("cls, exe, want", [
    ("CASCADIA_HOSTING_WINDOW_CLASS", "windowsterminal.exe", True),
    ("ConsoleWindowClass", "powershell.exe", True),
    ("mintty", "mintty.exe", True),
    ("Chrome_WidgetWin_1", "claude.exe", False),
    ("OpusApp", "winword.exe", False),
])
def test_terminal_detection(monkeypatch, cls, exe, want):
    monkeypatch.setattr(keys_win, "window_class_and_exe", lambda h: (cls, exe))
    assert keys_win.is_terminal_window(123) is want


@pytest.mark.integration
def test_real_window_class_and_exe_are_read():
    root = tk.Tk()
    try:
        root.withdraw()
        root.update()
        cls, exe = keys_win.window_class_and_exe(int(root.wm_frame(), 16))
        assert cls == "TkTopLevel" and exe.startswith("python")
        assert keys_win.is_terminal_window(int(root.wm_frame(), 16)) is False
    finally:
        root.destroy()


def test_real_deps_has_terminal_check():
    assert hasattr(inplace_polish.Deps, "is_terminal")
