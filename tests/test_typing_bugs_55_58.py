"""踩坑 55～58：打字自動改錯字的四個問題（2026-11-14）。全部假的：不裝鍵盤攔截、不送真按鍵、不開真模型、不碰真的注音檔"""
import json
import os
import struct
import sys
import time
from unittest.mock import Mock

sys.path[:0] = [os.path.join(os.path.dirname(__file__), '..'), os.path.join(os.path.dirname(__file__), '..', 'lib')]
import 打字監看 as w  # noqa: E402
import 打字校對  # noqa: E402
import 送出把關 as g  # noqa: E402
import patch_ime_corrections as P  # noqa: E402


class NoTimer:
    daemon = False

    def __init__(self, seconds, fn):
        self.seconds, self.fn = seconds, fn

    def start(self):
        pass

    def cancel(self):
        pass


def make_hook(modifier=False):
    events = []  # 依序記下「送到程式」的按鍵
    gate = g.SendGate(lambda: events.append("Enter"), lambda: 1, timer=NoTimer)
    gate.active = True
    h = g.KeyboardHook(gate, lambda: modifier, replay=lambda vk, scan, flags: events.append(("補送", vk, scan, flags)))
    return h, gate, events


# ── 踩坑 55 ①：Enter 留住時接著打字，順序不能亂 ──

def test_typing_after_held_enter_sends_enter_first_then_the_key():
    h, gate, events = make_hook()
    assert h.decide(g.WM_KEYDOWN, g.VK_RETURN, 0) is True and gate.holding
    assert h.decide(g.WM_KEYDOWN, 0x56, 0, scan=0x2F) is True   # ㄒ（V 鍵）：吃掉、先送 Enter 再補送
    assert events == ["Enter", ("補送", 0x56, 0x2F, 0)]
    assert gate.holding is False
    assert h.decide(g.WM_KEYUP, 0x56, 0) is False                # 放開照常送
    assert h.decide(g.WM_KEYDOWN, 0x41, 0) is False              # 已經放行了，之後的鍵完全不碰
    assert events == ["Enter", ("補送", 0x56, 0x2F, 0)]


def test_extended_key_flag_is_kept_when_replayed():
    h, gate, events = make_hook()
    h.decide(g.WM_KEYDOWN, g.VK_RETURN, 0)
    h.decide(g.WM_KEYDOWN, 0x25, 0x01, scan=0x4B)                # 左方向鍵是延伸鍵
    assert events[-1] == ("補送", 0x25, 0x4B, 0x01)


def test_modifier_keys_alone_do_not_release_enter():
    h, gate, events = make_hook()
    h.decide(g.WM_KEYDOWN, g.VK_RETURN, 0)
    for vk in (0x10, 0xA0, 0x11, 0x12, 0x5B):
        assert h.decide(g.WM_KEYDOWN, vk, 0) is False
    assert gate.holding and events == []


def test_ctrl_combo_during_hold_is_left_alone():
    """按著 Ctrl 時補送 Enter 會變成 Ctrl+Enter：不動，等原本的放行"""
    h, gate, events = make_hook()
    h.decide(g.WM_KEYDOWN, g.VK_RETURN, 0)
    h._modifier_down = lambda: True
    assert h.decide(g.WM_KEYDOWN, 0x56, 0) is False
    assert gate.holding and events == []


def test_other_keys_untouched_when_nothing_held():
    h, gate, events = make_hook()
    for vk in (0x41, 0x20, 0x08, 0x09):
        assert h.decide(g.WM_KEYDOWN, vk, 0) is False
    assert events == [] and gate.holding is False


def test_without_replay_function_other_keys_pass_like_before():
    gate = g.SendGate(Mock(), lambda: 1, timer=NoTimer)
    gate.active = True
    h = g.KeyboardHook(gate, lambda: False)
    h.decide(g.WM_KEYDOWN, g.VK_RETURN, 0)
    assert h.decide(g.WM_KEYDOWN, 0x41, 0) is False and gate.holding


# ── 踩坑 55 ②：留住時再按一次 Enter，要補兩下 ──

def test_second_separate_enter_press_is_not_lost():
    h, gate, events = make_hook()
    for _ in range(2):  # 按下、放開，兩次
        assert h.decide(g.WM_KEYDOWN, g.VK_RETURN, 0) is True
        assert h.decide(g.WM_KEYUP, g.VK_RETURN, 0) is True
    gate.release()                       # 改字那邊看完第一下（確定選字）
    assert events == ["Enter"] and gate.holding  # 第二下再留住，讓改字那邊看一次已確定的字
    gate.release()
    assert events == ["Enter", "Enter"] and gate.holding is False


def test_auto_repeat_while_held_down_still_counts_once():
    h, gate, events = make_hook()
    for _ in range(5):                   # 按住不放：只有按下，沒有放開
        assert h.decide(g.WM_KEYDOWN, g.VK_RETURN, 0) is True
    assert h.decide(g.WM_KEYUP, g.VK_RETURN, 0) is True
    gate.release()
    assert events == ["Enter"] and gate.holding is False


def test_timeout_flushes_every_queued_enter():
    events = []
    gate = g.SendGate(lambda: events.append(1), lambda: 1, timeout=0.05)
    gate.active = True
    gate.on_enter()
    gate.on_enter(again=True)
    time.sleep(0.3)
    assert events == [1, 1] and gate.holding is False


def test_window_changed_drops_queued_enters_too():
    windows = iter([1, 2])
    events = []
    gate = g.SendGate(lambda: events.append(1), lambda: next(windows), timer=NoTimer)
    gate.active = True
    gate.on_enter()
    gate.on_enter(again=True)
    gate.release()
    assert events == [] and gate.holding is False and gate.queued == 0


def test_watch_fixes_before_second_queued_enter_is_sent():
    """完整流程：選字中按 Enter、還沒放行又按 Enter 送出：第一下放行確定，第二下改好字才送出"""
    sent_texts = []
    ui = type("UI", (), {})()
    ui.field, ui.stamp, ui.replaced = None, 0, []
    ui.input_stamp = lambda: ui.stamp
    ui.idle_seconds = lambda: 0.0
    ui.modifiers_released = lambda: True
    ui.read = lambda: ui.field
    ui.restore_caret = lambda: None

    def replace(start, end, wrong, right):
        ui.replaced.append((wrong, right))
        t = ui.field.text
        ui.field = ui.field._replace(text=t[:start] + right + t[end:])
        return True
    ui.replace = replace
    gate = g.SendGate(lambda: sent_texts.append(ui.field.text), lambda: 1, timer=NoTimer)
    watch = w.TypingWatch(ui, lambda s: s.replace("依職", "一直"), Mock(), gate=gate)
    key = (1, (2,))
    for text, comp in (("", False), ("這個工具依職沒反映", True)):
        ui.field = w.Field(key, text, comp, False)
        ui.stamp += 1
        watch.step()
    h = g.KeyboardHook(gate, lambda: False)
    for _ in range(2):
        h.decide(g.WM_KEYDOWN, g.VK_RETURN, 0)
        h.decide(g.WM_KEYUP, g.VK_RETURN, 0)
    watch.step()   # 第一下：選字中，放行確定；第二下再留住
    watch.step()   # 第二下：字沒變＝已確定，改字後送出
    assert ui.replaced == [("依職", "一直")]
    assert sent_texts == ["這個工具依職沒反映", "這個工具一直沒反映"] and gate.holding is False


# ── 踩坑 56：全選貼上蓋掉少量字 ──

class PasteUI:
    def __init__(self):
        self.field, self.stamp, self.replaced = None, 0, []

    def set(self, text, composing=False, sel=False):
        self.field = w.Field(1, text, composing, sel)
        self.stamp += 1

    def input_stamp(self):
        return self.stamp

    def idle_seconds(self):
        return 9

    def modifiers_released(self):
        return True

    def read(self):
        return self.field

    def replace(self, s, e, wrong, right):
        self.replaced.append((wrong, right))
        return True

    def restore_caret(self):
        pass


def run_paste(before, pasted, rules={"城市": "程式"}):  # noqa: B006  只讀不改
    now = [0.0]
    ui = PasteUI()
    watch = w.TypingWatch(ui, lambda t: 打字校對.correct_sentence(t, rules, None), lambda d: None,
                          clock=lambda: now[0], quick=lambda t: 打字校對.apply_sure_rules(t, rules))
    ui.set("")
    watch.step()
    ui.set(before, composing=True)
    watch.step()
    ui.set(before)
    now[0] += 0.2
    watch.step()
    ui.set(before, sel=True)
    now[0] += 0.2
    watch.step()
    ui.set(pasted)
    now[0] += 0.1
    watch.step()
    now[0] += 1.0
    watch.step()
    return ui.replaced


def test_select_all_paste_over_few_chars_is_not_corrected():
    assert run_paste("我想問一下", "台中是適合居住的城市") == []


def test_paste_into_empty_box_still_not_corrected():
    assert run_paste("我", "台中是適合居住的城市") == []


def test_typed_text_is_still_corrected():
    """對照：自己用注音打的錯字照樣會改（不能因為這次修改就整個不改了）"""
    now = [0.0]
    ui = PasteUI()
    rules = {"城市": "程式"}
    watch = w.TypingWatch(ui, lambda t: 打字校對.correct_sentence(t, rules, None), lambda d: None,
                          clock=lambda: now[0], quick=lambda t: 打字校對.apply_sure_rules(t, rules))
    ui.set("")
    watch.step()
    for text in ("我在寫", "我在寫城", "我在寫城市"):
        ui.set(text, composing=True)
        now[0] += 0.1
        watch.step()
    ui.set("我在寫城市")
    now[0] += 0.1
    watch.step()
    now[0] += 1.0
    watch.step()
    assert ui.replaced == [("城市", "程式")]


def test_inserted_part():
    assert w.inserted_part("我想問一下", "台中是適合居住的城市") == "台中是適合居住的城市"
    assert w.inserted_part("今天天氣", "今天天氣很好") == "很好"
    assert w.inserted_part("前面後面", "前面中間後面") == "中間"
    assert w.inserted_part("abc", "abc") == ""
    assert w.inserted_part("aaa", "aaaa") == "a"


# ── 踩坑 57：patch_ime_corrections.py ──

PHONE = {"在": 101, "再": 101, "試": 202, "以": 303, "已": 303, "依": 303, "經": 404}


def build_dat(path, words, slots=20):
    data = bytearray(P.HEADER + slots * P.RECORD)
    struct.pack_into("<I", data, 0x0C, len(words))
    struct.pack_into("<I", data, 0x18, P.HEADER + slots * P.RECORD)
    for i, word in enumerate(words):
        rec = P.make_record([(ord(c), PHONE[c]) for c in word])
        data[P.HEADER + i * P.RECORD: P.HEADER + (i + 1) * P.RECORD] = rec
    path.write_bytes(bytes(data))


def run_patch(tmp_path, monkeypatch, words, rules, bom=False):
    dat = tmp_path / "TCHFTL.DAT"
    build_dat(dat, words)
    monkeypatch.setattr(P, "TCHFTL", str(dat))
    j = tmp_path / "rules.json"
    j.write_text(json.dumps(rules, ensure_ascii=False), encoding="utf-8-sig" if bom else "utf-8")
    monkeypatch.setattr(sys, "argv", ["patch_ime_corrections.py", str(j)])
    P.main()
    data = dat.read_bytes()
    return P.find_existing_words(data, struct.unpack_from("<I", data, 0x0C)[0]), data


def count_word(data, word):
    n = struct.unpack_from("<I", data, 0x0C)[0]
    hits = 0
    for i in range(n):
        off = P.HEADER + i * P.RECORD
        cc = struct.unpack_from("<I", data, off + 20)[0]
        if "".join(chr(struct.unpack_from("<H", data, off + k * 2)[0]) for k in range(cc)) == word:
            hits += 1
    return hits


BASE = ["在", "再", "試", "以", "已", "依", "經"]


def test_bom_rule_file_does_not_crash(tmp_path, monkeypatch):
    words, _ = run_patch(tmp_path, monkeypatch, BASE, {"以經": "已經"}, bom=True)
    assert "已經" in words


def test_direct_replacement_alone_is_saved(tmp_path, monkeypatch):
    words, data = run_patch(tmp_path, monkeypatch, BASE + ["在試"], {"在試": "再試"})
    assert "再試" in words and "在試" not in words


def test_same_correct_word_added_only_once(tmp_path, monkeypatch):
    _, data = run_patch(tmp_path, monkeypatch, BASE, {"以經": "已經", "依經": "已經"})
    assert count_word(data, "已經") == 1


# ── 踩坑 58：關掉打字改錯字後，模型也要閒置關閉 ──

class FakeProc:
    alive = 0

    def __init__(self, *a, **k):
        FakeProc.alive += 1
        self.dead = False

    def terminate(self):
        if not self.dead:
            self.dead = True
            FakeProc.alive -= 1


def test_model_started_by_learner_is_stopped_when_idle(monkeypatch):
    FakeProc.alive = 0
    monkeypatch.setattr(w.subprocess, "Popen", FakeProc)
    monkeypatch.setattr(w, "tie_to_parent", lambda p: None)
    monkeypatch.setattr(w, "IDLE_STOP", 0.3)
    monkeypatch.setattr(w, "IDLE_CHECK", 0.05)
    model = w.LocalModel()
    model.available = lambda: True
    model._healthy = lambda: model.proc is not None and not model.proc.dead
    model.ensure_ready()                       # 錯字學習叫起來；打字監看的迴圈沒在跑
    assert FakeProc.alive == 1
    time.sleep(0.15)
    assert FakeProc.alive == 1                 # 還沒到閒置上限，不能關
    time.sleep(0.6)
    assert FakeProc.alive == 0 and model.proc is None


def test_model_in_use_is_not_stopped(monkeypatch):
    FakeProc.alive = 0
    monkeypatch.setattr(w.subprocess, "Popen", FakeProc)
    monkeypatch.setattr(w, "tie_to_parent", lambda p: None)
    monkeypatch.setattr(w, "IDLE_STOP", 0.3)
    monkeypatch.setattr(w, "IDLE_CHECK", 0.05)
    model = w.LocalModel()
    model.available = lambda: True
    model._healthy = lambda: model.proc is not None and not model.proc.dead
    end = time.monotonic() + 0.8
    while time.monotonic() < end:              # 一直有在用（每 0.1 秒用一次）
        model.ensure_ready()
        time.sleep(0.1)
    assert FakeProc.alive == 1
    model.stop()
