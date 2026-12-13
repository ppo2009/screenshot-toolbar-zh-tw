"""
原地潤稿（快捷鍵）測試：打完字按 Ctrl+Alt+R／E／F → 抓字 → AI → 換掉原文。
全部用假的鍵盤、剪貼簿、前景視窗，不會真的對董事長的螢幕按鍵。
"""
import ctypes
import importlib.util
import os
import sys

import pytest

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
import inplace_polish  # noqa: E402
import keys_win  # noqa: E402


class FakeDeps:
    """模擬一個輸入框：selected＝有沒有反白；copyable＝這個視窗能不能複製"""

    def __init__(self, box="我以經打完字了", selected=None, copyable=True, released=True, switch_window=False):
        self.box, self.selected, self.copyable = box, selected, copyable
        self.released, self.switch_window = released, switch_window
        self.clip, self._seq, self.sent, self.window = "舊的剪貼簿", 1, [], 100
        self.all_selected = False

    def keys_free(self):
        return self.wait_release()

    def wait_release(self):
        return self.released

    def send(self, letter):
        self.sent.append(letter)
        if letter == "A":
            self.all_selected = True
        elif letter == "C" and self.copyable:
            text = self.selected if self.selected is not None else (self.box if self.all_selected else None)
            if text is not None:
                self.clip, self._seq = text, self._seq + 1
        elif letter == "V":
            self.box = self.clip

    def seq(self):
        return self._seq

    def foreground(self):
        if self.switch_window and "C" in self.sent:
            return 999  # 等 AI 的時候使用者切到別的視窗
        return self.window

    def get_text(self):
        return self.clip

    def set_text(self, text):
        self.clip, self._seq = text, self._seq + 1
        return True

    def sleep(self, s):
        pass


def fake_ai(mode, text):
    return f"〔{mode}〕" + text.replace("以經", "已經")


def test_no_selection_grabs_whole_box_and_replaces():
    d = FakeDeps()
    status, msg = inplace_polish.run("潤稿", fake_ai, d)
    assert status == "replaced" and d.box == "〔潤稿〕我已經打完字了"
    assert d.sent == ["C", "A", "C", "C", "V"]  # 貼上前再複製一次，確認反白還在
    assert "Enter" in msg


def test_selection_only_processes_selected_text():
    d = FakeDeps(selected="以經")
    status, _ = inplace_polish.run("改錯字", fake_ai, d)
    assert status == "replaced" and d.sent == ["C", "C", "V"]  # 有反白就不全選；第二次 C 是貼上前確認
    assert d.clip == "〔改錯字〕已經"


def test_switching_window_does_not_paste():
    """等 AI 時換了視窗：不貼（不會貼錯地方），結果留在剪貼簿"""
    d = FakeDeps()

    def slow_ai(mode, text):
        d.window = 999  # 等 AI 的時候切走
        return fake_ai(mode, text)
    status, msg = inplace_polish.run("潤稿", slow_ai, d)
    assert status == "clipboard" and "V" not in d.sent
    assert d.box == "我以經打完字了" and d.clip.startswith("〔潤稿〕")
    assert "Ctrl+V" in msg


def test_empty_box():
    d = FakeDeps(box="   ")
    called = []
    status, msg = inplace_polish.run("潤稿", lambda m, t: called.append(1), d)
    assert status == "error" and "空" in msg and not called and "V" not in d.sent


@pytest.mark.slow
def test_window_that_cannot_copy():
    d = FakeDeps(copyable=False)
    status, msg = inplace_polish.run("潤稿", fake_ai, d)
    assert status == "error" and "抓不到" in msg and "V" not in d.sent


def test_ai_error_keeps_original():
    def boom(mode, text):
        raise RuntimeError("本月 API 額度用完了")

    d = FakeDeps()
    status, msg = inplace_polish.run("潤稿", boom, d)
    assert status == "error" and "額度用完" in msg
    assert "V" not in d.sent and d.box == "我以經打完字了"


def test_keys_still_held():
    d = FakeDeps(released=False)
    status, _ = inplace_polish.run("潤稿", fake_ai, d)
    assert status == "error" and d.sent == []


def test_sendinput_struct_size_is_correct_for_64bit():
    """INPUT 結構大小錯了 SendInput 會整批失敗（64 位元是 40 位元組）"""
    assert ctypes.sizeof(keys_win.INPUT) == (40 if ctypes.sizeof(ctypes.c_void_p) == 8 else 28)


def test_hotkeys_registered_for_existing_modes():
    spec = importlib.util.spec_from_file_location("文字修正_hk", os.path.join(HERE, "文字修正.pyw"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    modes = [m for _, m in mod.INPLACE_HOTKEYS.values()]
    assert modes == ["潤稿", "改錯字", "改寫正式"]
    assert all(m in mod.claude_ai.TEXT_MODES for m in modes)
