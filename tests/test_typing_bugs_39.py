"""踩坑 39：打字校對三個問題（2026-11-07 查出）
1. 看到就改的規則拆壞旁邊的常用詞：「可以完成」→「可已完成」、「專案」→「專按」、「阿姨」→「啊姨」
2. 錯字學習把前後兩則不相干的訊息當成「自己改字」，學成錯字寫進詞庫（幫我傳一下→幫我存一下）
3. 打過注音後貼上的文章也被改
"""
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
import 打字校對 as T  # noqa: E402
import 打字監看 as W  # noqa: E402
import 錯字學習 as L  # noqa: E402

WORDS = {"可以": 61525, "專案": 7180, "阿姨": 332, "玩了": 500, "完了": 3000, "完成": 9000, "已經": 9000,
         "上傳": 900, "匯錢": 60, "讓利": 80}
RULES = {"以完成": "已完成", "案完成": "按完成", "不是阿": "不是啊", "忙玩": "忙完", "以經": "已經"}


@pytest.mark.parametrize("text", ["這樣就可以完成了", "專案完成了", "不是阿姨做的"])
def test_sure_rule_does_not_break_neighbour_word(text):
    assert T.apply_sure_rules(text, RULES, WORDS) == text


@pytest.mark.parametrize("text,want", [("我以經上傳了", "我已經上傳了"), ("我忙玩了", "我忙完了"),
                                       ("他以完成報告", "他已完成報告")])
def test_sure_rule_still_fixes_real_typos(text, want):
    assert T.apply_sure_rules(text, RULES, WORDS) == want


def test_only_the_occurrence_inside_a_word_is_kept():
    assert T.apply_sure_rules("可以完成，他以完成", RULES, WORDS) == "可以完成，他已完成"


# --- 2. 錯字學習 ---
def test_learner_rejects_change_that_does_not_form_a_word():
    assert not L.fix_forms_word("我傳一", "我存一", WORDS)
    assert L.fix_forms_word("到會錢", "到匯錢", WORDS)


class _UI:
    def __init__(self):
        self.field, self.tick = None, 0

    def input_stamp(self):
        return self.tick

    def idle_seconds(self):
        return 10

    def modifiers_released(self):
        return True

    def read(self):
        return self.field

    def replace(self, *a):
        return True

    def restore_caret(self):
        pass


class _Gate:
    def __init__(self):
        self.holding, self.active = False, False

    def release(self):
        self.holding = False


def _watch(monkeypatch, quick=lambda s: s):
    monkeypatch.setattr(W, "write_note", lambda *a, **k: None)
    clock = [0.0]
    ui, gate = _UI(), _Gate()
    w = W.TypingWatch(ui, quick, lambda d: None, clock=lambda: clock[0], gate=gate, quick=quick)
    seen = []
    w.on_self_fix = lambda old, new: seen.append((old, new))

    def put(text, composing=False):
        ui.field = W.Field(("chat", 1), text, composing, False)
        ui.tick += 1
        w.step()
        clock[0] += 0.2

    def pause():
        clock[0] += 1
        ui.tick += 1
        w.step()

    def send():
        gate.holding = True
        ui.tick += 1
        w.step()
        put("")
        clock[0] += 1
    return w, ui, put, pause, send, seen


def test_two_unrelated_messages_are_not_a_self_fix(monkeypatch):
    w, ui, put, pause, send, seen = _watch(monkeypatch)
    put("")
    put("幫我傳一下", True), put("幫我傳一下"), send()
    put("幫我存一下", True), put("幫我存一下"), send()
    assert seen == []


def test_real_self_fix_in_same_message_still_reported(monkeypatch):
    """自我檢查：同一則裡刪掉重打，還是要通知錯字學習"""
    w, ui, put, pause, send, seen = _watch(monkeypatch)
    put("")
    put("我到會錢給你", True), put("我到會錢給你"), pause()
    put("我到匯錢給你", True), put("我到匯錢給你"), pause()
    assert seen == [("我到會錢給你", "我到匯錢給你")]


# --- 3. 貼上的不碰 ---
def test_pasted_text_after_ime_is_left_alone(monkeypatch):
    fixed = []
    w, ui, put, pause, send, seen = _watch(monkeypatch, quick=lambda s: fixed.append(s) or s.replace("可以", "可已"))
    put("")
    put("好", True), put("好")
    put("好\n這份文件說明可以完成的項目")
    pause()
    assert not any("可以" in s for s in fixed)
