"""整套審查第三批（2026-12-13，踩坑 90～93）：打字改字、原地潤稿、不等模型、失敗不能算成功。
編輯、框選、AI 回應、YouTube、字幕在 test_review_batch3_screen.py"""
import ctypes
import http.client
import importlib.util
import os
import queue
import sys
import threading
import time
import tkinter as tk
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from PIL import Image

HERE = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..')
sys.path[:0] = [HERE, os.path.join(HERE, 'lib')]


def _load(name, file):
    spec = importlib.util.spec_from_file_location(name, os.path.join(HERE, file),
                                                  loader=importlib.machinery.SourceFileLoader(name, os.path.join(HERE, file)))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


mod = _load("截圖_review3", "工具列.py")
text = _load("文字修正_review3", "文字修正.pyw")
import AI對話  # noqa: E402
import inplace_polish  # noqa: E402
import keys_win  # noqa: E402
import 打字監看 as w  # noqa: E402
import 文字辨識  # noqa: E402
import 螢幕視窗  # noqa: E402
import 送出把關 as g  # noqa: E402
import 錯字學習  # noqa: E402

KEY, OTHER = (1, (2,)), (1, (3,))


@pytest.fixture
def root():
    r = tk.Tk()
    r.withdraw()
    yield r
    r.destroy()


def pump(widget, seconds):
    end = time.time() + seconds
    while time.time() < end:
        widget.update()
        time.sleep(0.01)


# --- 踩坑 90：動手前確認、動手後讀回來 ---

class Element:
    def __init__(self, key=KEY, password=False):
        self.CurrentProcessId, self._id, self.CurrentIsPassword = key[0], key[1], password

    def GetRuntimeId(self):
        return self._id


def windows_ui(monkeypatch, content, focus=None, lands=True):
    """假的輸入框：content 是 [文字]；lands＝送出的字有沒有真的進去"""
    ui = object.__new__(w.WindowsUI)
    ui._key, ui._caret, ui.U = KEY, None, None
    ui.auto = SimpleNamespace(GetFocusedElement=lambda: focus or Element())
    sent, selected = [], []

    class Range:
        def __init__(self, start, length):
            self.start, self.length = start, length

        def GetText(self, n):
            return content[0][self.start:self.start + self.length]

        def Select(self):
            selected.append((self.start, self.length))

    def range_at(start, length):
        ui._same_field()
        return Range(start, length)

    def send(t):
        sent.append(t)
        if lands:
            s, n = selected[-1]
            content[0] = content[0][:s] + t + content[0][s + n:]
        return True
    ui._range_at = range_at
    monkeypatch.setattr(keys_win, "send_unicode", send)
    monkeypatch.setattr(w, "LAND_WAIT", 0.05)
    return ui, sent, selected


def test_replace_confirms_text_landed(monkeypatch):
    ui, sent, _ = windows_ui(monkeypatch, ["我在試"])
    assert ui.replace(1, 2, "在", "再") is True and sent == ["再"]


def test_replace_reports_when_text_never_lands(monkeypatch):
    ui, sent, _ = windows_ui(monkeypatch, ["我在試"], lands=False)
    assert ui.replace(1, 2, "在", "再") is None and sent == ["再"]


@pytest.mark.parametrize("focus", [Element(OTHER), Element(password=True)])
def test_replace_refuses_other_field_or_password(monkeypatch, focus):
    ui, sent, selected = windows_ui(monkeypatch, ["我在試"], focus=focus)
    assert ui.replace(1, 2, "在", "再") is False and sent == [] and selected == []


class FakeUI:
    def __init__(self):
        self.field, self.stamp, self.idle, self.mods_free = None, 0, 9.0, True
        self.replaced, self.answers = [], []

    def input_stamp(self):
        return self.stamp

    def idle_seconds(self):
        return self.idle

    def modifiers_released(self):
        return self.mods_free

    def read(self):
        return self.field

    def replace(self, start, end, wrong, right):
        self.replaced.append((wrong, right))
        answer = self.answers.pop(0) if self.answers else True
        if answer:
            t = self.field.text
            self.field = self.field._replace(text=t[:start] + right + t[end:])
        return answer

    def restore_caret(self):
        pass


SENT, FIXED = "等我忙完在說，等我有空在說", "等我忙完再說，等我有空再說"


def watcher(gate=None, corrector=None):
    now = [100.0]
    ui = FakeUI()
    watch = w.TypingWatch(ui, corrector or (lambda s: s.replace("在說", "再說")), Mock(), clock=lambda: now[0], gate=gate)

    def show(t, composing=False, key=KEY):
        ui.field = w.Field(key, t, composing, False)
        ui.stamp += 1
        watch.step()

    def settle():
        now[0] += 1
        watch.step()
    return ui, watch, show, settle


def type_sentence(show, t=SENT):
    show("")
    show(t, composing=True)
    show(t)


def test_stops_after_text_that_did_not_land():
    ui, watch, show, settle = watcher()
    type_sentence(show)
    ui.answers = [None]
    settle()
    assert ui.replaced == [("在", "再")]  # 第二處不動
    watch.notify.assert_not_called()


def test_caret_is_left_alone_after_stopping_midway():
    """停手後再搬游標，晚到的字會打到游標那裡（踩坑 96）"""
    ui, watch, show, settle = watcher()
    ui.restore_caret = lambda: pytest.fail("停手了還在動游標")
    type_sentence(show)
    ui.answers = [None]
    settle()


def test_text_of_another_field_is_not_taken_as_ours():
    ui, watch, show, settle = watcher()
    type_sentence(show)
    ui.restore_caret = lambda: setattr(ui, "field", w.Field(OTHER, "在說", True, False))  # 改完的瞬間焦點換走
    settle()
    assert watch.committed is None or watch.committed[0] == KEY
    assert watch._read().composing is True


class Gate:
    """假的把關：holding 照腳本一次次回答，最後一個一直用"""
    active = True

    def __init__(self, *script):
        self.script, self.released = list(script), 0

    @property
    def holding(self):
        return self.script.pop(0) if len(self.script) > 1 else self.script[0]

    def release(self):
        self.released += 1


def send_with(gate, mods_free=True):
    ui, watch, show, _ = watcher()
    type_sentence(show)
    watch.gate, ui.mods_free = gate, mods_free
    watch._handle_held_enter(ui.field, ui.stamp)
    return ui


def test_sending_still_fixes_while_enter_is_held():
    gate = Gate(True)
    assert send_with(gate).field.text == FIXED and gate.released == 1


def test_sending_does_not_fix_after_enter_was_released():
    assert send_with(Gate(False)).replaced == []


def test_sending_stops_midway_when_enter_is_released():
    assert len(send_with(Gate(True, True, False)).replaced) == 1  # 確認時、第一處之前還留著，第二處之前放行了


def test_sending_does_not_fix_with_ctrl_down():
    assert send_with(Gate(True), mods_free=False).replaced == []


def test_same_text_typed_again_is_not_treated_as_committed():
    """送出「在說」之後又打「在說」：還在選字，不能拿上次按過確定當理由去動它"""
    ui, watch, _, _ = watcher()
    ui.field = w.Field(KEY, "在說", True, False)
    watch.committed = (KEY, "在說")
    assert watch._read().composing is False
    ui.field = w.Field(KEY, "", False, False)
    watch._read()
    ui.field = w.Field(KEY, "在說", True, False)
    assert watch._read().composing is True


def test_committed_text_belongs_to_one_field():
    ui, watch, _, _ = watcher()
    watch.committed = (KEY, "在說")
    ui.field = w.Field(OTHER, "在說", True, False)
    assert watch._read().composing is True


def test_undo_is_only_recognised_in_the_same_field():
    ui, watch, show, settle = watcher()
    type_sentence(show)
    settle()
    assert ui.field.text == FIXED
    show("別的", key=OTHER)
    show(SENT, key=OTHER)  # 別的輸入框剛好出現一樣的字
    assert watch.rejected == set()
    show(FIXED)
    show(SENT)
    assert watch.rejected == {("在", "再")}


def hook(shift_only):
    events = []
    gate = g.SendGate(lambda: events.append("Enter"), lambda: 1, timer=lambda s, f: Mock())
    gate.active = True
    h = g.KeyboardHook(gate, lambda: False, replay=lambda vk, scan, flags: events.append(vk), shift_only=lambda: shift_only)
    assert h.decide(g.WM_KEYDOWN, g.VK_RETURN, 0) is True
    return h, gate, events


def test_shifted_key_waits_behind_held_enter():
    h, gate, events = hook(shift_only=True)
    h._modifier_down = lambda: True
    assert h.decide(g.WM_KEYDOWN, 0x41, 0) is True and events == ["Enter", 0x41]


def test_shift_enter_after_held_enter_keeps_order():
    h, gate, events = hook(shift_only=True)
    h._modifier_down = lambda: True
    assert h.decide(g.WM_KEYDOWN, g.VK_RETURN, 0) is True and events == []  # 同一下按住的連發
    h.decide(g.WM_KEYUP, g.VK_RETURN, 0)
    assert h.decide(g.WM_KEYDOWN, g.VK_RETURN, 0) is True and events == ["Enter", g.VK_RETURN]


def test_enter_released_with_alt_down_is_still_matched():
    h, gate, events = hook(shift_only=False)
    assert h.decide(g.WM_SYSKEYUP, g.VK_RETURN, 0) is True and h._swallow_up is False


@pytest.mark.parametrize("held,want", [
    (set(), [(0x0D, 0), (0x0D, 2)]),
    ({0xA0}, [(0xE8, 0), (0xE8, 2), (0xA0, 2), (0x0D, 0), (0x0D, 2), (0xA0, 0), (0xE8, 0), (0xE8, 2)]),
])
def test_enter_is_sent_without_shift(monkeypatch, held, want):
    """按著 Shift 送 Enter 會變成換行：先放開、送完再按回去。假的 SendInput，不會真的送鍵"""
    got = []

    def send_input(n, arr, size):
        got.extend((arr[i].u.ki.wVk, arr[i].u.ki.dwFlags) for i in range(n))
        return n
    monkeypatch.setattr(keys_win, "_user32", SimpleNamespace(SendInput=send_input,
                                                             GetAsyncKeyState=lambda k: -32768 if k in held else 0))
    assert keys_win.send_enter() is True and got == want


# --- 踩坑 90：原地潤稿 ---

class Polish:
    """假的輸入框；on_send 可以在某個鍵送出後改變狀況"""

    def __init__(self, box="我以經打完", selected=None):
        self.box, self.selected, self.clip, self.n, self.sent = box, selected, "原本複製的", 1, []
        self.window, self.released, self.on_send = 100, True, lambda letter: None

    def keys_free(self):
        return self.wait_release()

    def wait_release(self):
        return self.released

    def send(self, letter):
        self.sent.append(letter)
        if letter == "A":
            self.selected = self.box
        elif letter == "C" and self.selected is not None:
            self.clip, self.n = self.selected, self.n + 1
        elif letter == "V":
            self.box = self.clip
        self.on_send(letter)

    def seq(self):
        return self.n

    def foreground(self):
        return self.window

    def get_text(self):
        return self.clip

    def set_text(self, t):
        self.clip, self.n = t, self.n + 1
        return True

    def sleep(self, s):
        pass


@pytest.fixture(autouse=True)
def short_waits(monkeypatch):
    monkeypatch.setattr(inplace_polish, "COPY_WAIT", 0.03)
    monkeypatch.setattr(inplace_polish, "LATE_COPY_WAIT", 0.03)


def test_polish_does_not_select_all_in_another_window():
    d = Polish()
    d.on_send = lambda letter: setattr(d, "window", 999)  # 第一次複製後就切走
    status, _ = inplace_polish.run("潤稿", lambda m, t: pytest.fail("不該送 AI"), d)
    assert status == "error" and d.sent == ["C"] and d.clip == "原本複製的"


def test_polish_does_not_paste_when_window_changes_at_the_last_moment():
    d = Polish(selected="我以經打完")
    d.on_send = lambda letter: setattr(d, "window", 999) if d.sent == ["C", "C"] else None
    status, _ = inplace_polish.run("潤稿", lambda m, t: "潤好的", d)
    assert status == "clipboard" and "V" not in d.sent and d.clip == "潤好的"


def test_polish_does_not_send_keys_while_shift_is_down():
    d = Polish(selected="我以經打完")

    def ai(mode, t):
        d.released = False
        return "潤好的"
    status, msg = inplace_polish.run("潤稿", ai, d)
    assert status == "clipboard" and d.sent == ["C"] and "按著" in msg


def test_polish_does_not_wait_for_keys_right_before_pasting():
    """最後一刻按著鍵＝人在做別的事；等他放開再貼，會貼到已經變了的內容上"""
    d = Polish(selected="我以經打完")
    d.keys_free = lambda: False
    status, _ = inplace_polish.run("潤稿", lambda m, t: "潤好的", d)
    assert status == "clipboard" and "V" not in d.sent


def test_polish_failure_keeps_what_the_user_copied_meanwhile():
    d = Polish()

    def ai(mode, t):
        d.set_text("等的時候新複製的")
        raise RuntimeError("沒額度")
    inplace_polish.run("潤稿", ai, d)
    assert d.clip == "等的時候新複製的"


def test_polish_failure_gives_clipboard_back():
    d = Polish()

    def ai(mode, t):
        raise RuntimeError("沒額度")
    status, _ = inplace_polish.run("潤稿", ai, d)
    assert status == "error" and d.clip == "原本複製的"


def test_clipboard_watcher_resume_ignores_current_clipboard():
    seq = [5]
    c = text.ClipboardWatcher(dict, Mock(), Mock(), get_seq=lambda: seq[0])
    c._read_clipboard = lambda: "潤好的"
    c.paused = True
    c.resume()
    assert c.paused is False and c._last == "潤好的" and c._changed() is False
    seq[0] = 6
    assert c._changed() is True


# --- 踩坑 91：打字不等模型 ---

@pytest.fixture
def model(tmp_path):
    for n in ("x.exe", "x.gguf"):
        (tmp_path / n).write_text("")
    return w.LocalModel(exe=str(tmp_path / "x.exe"), model=str(tmp_path / "x.gguf"), port=1)


def test_chat_never_starts_the_model(model, monkeypatch):
    monkeypatch.setattr(w.subprocess, "Popen", lambda *a, **k: pytest.fail("打字時不能啟動模型"))
    model._healthy = lambda *a: False
    with pytest.raises(OSError):
        model.chat([], 1)


def test_learner_chat_starts_the_model(model):
    """錯字學習在背景跑：模型沒開要自己叫起來，不然永遠學不到"""
    started = []
    model.ensure_ready = lambda: started.append(1)
    model.chat = lambda m, n: "好"
    panel = SimpleNamespace(_typing=SimpleNamespace(model=model))
    assert text.TextPanel._learner_chat(panel)([], 1) == "好" and started == [1]


def test_chat_respects_deadline(model, monkeypatch):
    model._healthy = lambda *a: True
    waits = []

    def urlopen(req, timeout):
        waits.append(timeout)
        raise TimeoutError
    monkeypatch.setattr(w.urllib.request, "urlopen", urlopen)
    for deadline in (time.monotonic() + 0.5, None):
        with pytest.raises(OSError):
            model.chat([], 1, deadline)
    assert 0 < waits[0] <= 0.5 and waits[1] == w.CHAT_TIMEOUT
    with pytest.raises(OSError):
        model.chat([], 1, time.monotonic() - 1)
    assert len(waits) == 2


def test_model_down_is_only_asked_once_per_sentence(model):
    """沒開時每問一次要白等 1 秒；一句話有好幾段，Enter 只留得住 2 秒"""
    waits = []
    model._healthy = lambda *a: waits.append(a) or False
    for _ in range(4):
        with pytest.raises(OSError):
            model.chat([], 1, time.monotonic() + 0.4)
    assert len(waits) == 1 and 0 < waits[0][0] <= 0.4
    model._ensure = lambda: None
    model.ensure_ready()
    assert model.down_until == 0.0  # 開好了就馬上能問


def test_half_answer_counts_as_model_down(model, monkeypatch):
    model._healthy = lambda *a: True

    def urlopen(req, timeout):
        raise http.client.IncompleteRead(b"")
    monkeypatch.setattr(w.urllib.request, "urlopen", urlopen)
    with pytest.raises(OSError):
        model.chat([], 1)


def test_sending_passes_deadline_to_the_model():
    limits = []
    ui, watch, show, settle = watcher(corrector=lambda s: limits.append(watch.model_deadline) or s)
    type_sentence(show)
    watch.gate = Gate(True)
    before = time.monotonic()
    watch._handle_held_enter(ui.field, ui.stamp)
    assert limits and all(before < d <= time.monotonic() + w.SEND_MODEL_LIMIT for d in limits)
    assert w.SEND_MODEL_LIMIT + w.LAND_WAIT < g.GATE_WAIT
    watch.gate, limits[:] = None, []
    type_sentence(show, "這句話不一樣啊")
    settle()
    assert limits == [None]  # 平常停手才改，不趕時間


def test_watcher_hands_deadline_to_chat(monkeypatch):
    t = w.TypingWatcher(dict, Mock())
    asked = []
    t.model = SimpleNamespace(available=lambda: True, chat=lambda m, n, d: asked.append(d) or "x")
    t.words = SimpleNamespace(get=lambda: None)
    t._watch = SimpleNamespace(model_deadline=12.5)
    monkeypatch.setattr(w.打字校對, "correct_sentence", lambda s, r, chat, words: chat([], 1))
    t._correct("一句話")
    assert asked == [12.5]


@pytest.mark.parametrize("code,retry", [(1, True), (None, False)])
def test_start_gives_up_when_model_dies_or_is_stopped(model, monkeypatch, code, retry):
    proc = SimpleNamespace(poll=lambda: code, terminate=lambda: None)
    monkeypatch.setattr(w.subprocess, "Popen", lambda *a, **k: proc)
    monkeypatch.setattr(w, "tie_to_parent", lambda p: None)
    checks = []

    def healthy():
        checks.append(1)
        if code is None and len(checks) == 4:
            model.stop()  # 載入途中被關掉
        return False
    model._healthy = healthy
    started = time.monotonic()
    with pytest.raises(OSError):
        model.ensure_ready()
    assert time.monotonic() - started < 3 and (model.retry_at > 0) is retry


# --- 踩坑 92：失敗不能算成功 ---

def learner(tmp_path, dict_text=None):
    d = tmp_path / "詞庫.json"
    if dict_text is not None:
        d.write_text(dict_text, encoding="utf-8-sig")
    return 錯字學習.TypoLearner(lambda: None, Mock(), dict_file=str(d), state_file=str(tmp_path / "狀態.json"),
                            backup_dir=str(tmp_path / "備份"), words_loader=lambda: {"一直"})


@pytest.fixture
def today(monkeypatch):
    def typed(state):
        state.setdefault("offsets", {})["a.jsonl"] = 999
        return ["這個工具依職沒反應"]
    monkeypatch.setattr(錯字學習, "typed_today", typed)
    monkeypatch.setattr(keys_win, "idle_seconds", lambda: 9999)


def offsets(ln):
    return ln._load_state().get("offsets", {})


def test_learner_does_not_mark_read_without_model(tmp_path, today):
    ln = learner(tmp_path, "{}")
    ln.scan(None)
    assert offsets(ln) == {}


def test_learner_does_not_mark_read_when_model_is_down(tmp_path, today):
    ln = learner(tmp_path, "{}")

    def down(m, n):
        raise OSError("連不上")
    ln.scan(down)
    assert offsets(ln) == {}
    ln.scan(lambda m, n: "這個工具依職沒反應")
    assert offsets(ln) == {"a.jsonl": 999}


def test_learner_does_not_read_without_word_list(tmp_path, today):
    ln = learner(tmp_path, "{}")
    ln.words_loader = lambda: None
    ln.scan(lambda m, n: pytest.fail("學不到東西，不用問"))
    assert offsets(ln) == {}


def test_learner_stops_asking_once_model_is_down(tmp_path, today, monkeypatch):
    monkeypatch.setattr(錯字學習, "typed_today", lambda state: ["這個工具依職沒反應，那個工具依職沒反應，全部工具依職沒反應"])
    asked = []

    def down(m, n):
        asked.append(1)
        raise OSError("連不上")
    learner(tmp_path, "{}").scan(down)
    assert len(asked) == 1


def test_learner_creates_missing_dictionary_but_keeps_broken_one(tmp_path):
    ln = learner(tmp_path)
    assert ln.add_rules({"依職": "一直"}) == 1 and ln._load_dict() == {"依職": "一直"}
    broken = learner(tmp_path, "{壞掉")
    with pytest.raises(ValueError):
        broken.add_rules({"依職": "一直"})
    with open(broken.dict_file, encoding="utf-8-sig") as f:
        assert f.read() == "{壞掉"


def test_dictionary_editor_and_learner_do_not_overwrite_each_other(tmp_path, monkeypatch):
    """詞庫管理存檔時，錯字學習剛好讀完還沒寫回：兩邊加的都要在"""
    ln = learner(tmp_path, '{"舊": "的"}')
    monkeypatch.setattr(text, "DICT_FILE", ln.dict_file)
    assert text.錯字學習.DICT_LOCK is 錯字學習.DICT_LOCK
    real, reading = ln._load_dict, threading.Event()

    def slow_load():
        data = real()
        reading.set()
        time.sleep(0.3)
        return data
    ln._load_dict = slow_load
    t = threading.Thread(target=ln.add_rules, args=({"依職": "一直"},))
    t.start()
    reading.wait(2)
    text.save_dict({"舊": "的", "手動": "加的"}, original={"舊": "的"})
    t.join()
    assert real() == {"舊": "的", "依職": "一直", "手動": "加的"}


@pytest.mark.parametrize("broken,want", [((), "✓ Codex＋Claude"), (("Claude",), "✗ Claude 沒重開成功")])
def test_restart_failure_is_reported(monkeypatch, broken, want):
    def restart(name):
        if name in broken:
            raise OSError("打不開")
    monkeypatch.setattr(mod, "restart_app", restart)
    monkeypatch.setattr(mod, "log", lambda t: None)
    tb = SimpleNamespace(reload_queue=queue.Queue(), reload_busy=True, arrow=Mock(), flash=Mock(), btn=None)
    mod.Toolbar._restart_worker(tb, ["Codex", "Claude"])
    mod.Toolbar._reload_poll(tb)
    tb.flash.assert_called_once_with(want, None)
    assert tb.reload_busy is False


def test_app_that_will_not_close_is_not_restarted(monkeypatch):
    monkeypatch.setattr(mod, "_ps", lambda cmd: "")
    monkeypatch.setattr(mod, "app_running", lambda name: True)
    monkeypatch.setattr(mod.time, "sleep", lambda s: None)
    monkeypatch.setattr(mod.os, "startfile", lambda p: pytest.fail("沒關掉就不能開"))
    with pytest.raises(RuntimeError):
        mod.restart_app("Claude")


def test_full_screen_without_sound_device_is_not_a_failure(monkeypatch):
    def no_sound(*a):
        raise RuntimeError("沒有音效裝置")
    monkeypatch.setattr(mod.winsound, "MessageBeep", no_sound)
    monkeypatch.setattr(mod, "grab_cursor_monitor", lambda: "圖")
    tb = SimpleNamespace(_store_capture=Mock(return_value=True), save_file=SimpleNamespace(get=lambda: False), btn="鈕",
                         save_desktop=SimpleNamespace(get=lambda: False),
                         flash=Mock(), attributes=Mock(), busy=True)
    mod.Toolbar._grab_full(tb)
    tb._store_capture.assert_called_once_with("圖", False, "鈕", desktop=False)  # 「同時存成 PNG 檔」關掉就不存
    tb.flash.assert_not_called()


def quick_ai(monkeypatch, describe):
    shown = []
    monkeypatch.setattr(mod, "ChatWindow", lambda m, png, t: shown.append(("對話", t)))
    monkeypatch.setattr(mod, "TextWindow", lambda m, t, failed=False: shown.append(("文字", failed)))
    monkeypatch.setattr(mod.claude_ai, "describe_image", describe)
    monkeypatch.setattr(mod.claude_ai, "load_api_key", lambda: "k")
    tb = SimpleNamespace(quick_ai_btn=Mock(), busy=True, after=lambda ms, f: (time.sleep(0.01), f()))
    mod.Toolbar._run_quick_ai(tb, Image.new("RGB", (9, 9)), "白話解釋")
    return shown


def test_explain_failure_opens_text_window_not_chat(monkeypatch):
    def fail(*a):
        raise mod.claude_ai.AIError("沒額度")
    assert quick_ai(monkeypatch, fail) == [("文字", True)]
    assert quick_ai(monkeypatch, lambda *a: "這是設定畫面") == [("對話", "這是設定畫面")]


@pytest.fixture
def chat(root, monkeypatch):
    monkeypatch.setattr(AI對話.claude_ai, "load_api_key", lambda: "k")
    monkeypatch.setattr(AI對話.ChatWindow, "lift", lambda self: None)
    win = AI對話.ChatWindow(root, b"png", "第一次的解釋")
    win.withdraw()
    return win


def test_failed_question_is_not_kept_and_can_be_resent(chat, monkeypatch):
    def fail(*a, **k):
        raise AI對話.claude_ai.AIError("連不上")
    monkeypatch.setattr(AI對話.claude_ai, "chat", fail)
    chat._entry.insert("1.0", "這是什麼")
    chat._send()
    pump(chat, 0.5)
    assert len(chat._messages) == 2  # 只有截圖和第一次的解釋
    assert chat._entry.get("1.0", "end-1c") == "這是什麼"
    monkeypatch.setattr(AI對話.claude_ai, "chat", lambda m, k, system="": "是設定")
    chat._send()
    pump(chat, 0.5)
    assert [m["role"] for m in chat._messages] == ["user", "assistant"] * 2


def test_send_is_ignored_while_waiting(chat, monkeypatch):
    asked = []
    monkeypatch.setattr(AI對話.claude_ai, "chat", lambda m, k, system="": asked.append(1) or time.sleep(0.3) or "好")
    chat._entry.insert("1.0", "一")
    chat._send()
    chat._entry.configure(state="normal")
    chat._entry.insert("1.0", "二")
    chat._send()
    pump(chat, 0.8)
    assert asked == [1]


def test_failed_mode_switch_is_not_an_answer_and_can_retry(chat, monkeypatch):
    calls = []

    def describe(mode, png, key):
        calls.append(mode)
        if len(calls) == 1:
            raise AI對話.claude_ai.AIError("連不上")
        return "翻好了"
    monkeypatch.setattr(AI對話.claude_ai, "describe_image", describe)
    label = chat.MODE_LABELS["翻譯"]
    chat._mode_var.set(label)
    pump(chat, 0.5)
    assert [m["role"] for m in chat._messages] == ["user"]
    chat._mode_var.set(label)  # 再選同一個就是重試
    pump(chat, 0.5)
    assert calls == ["翻譯", "翻譯"] and chat._messages[-1]["content"] == "翻好了"


# --- 踩坑 92、93：文字視窗 ---

@pytest.mark.parametrize("content,failed,copied", [("（一）開會通知", False, True), ("（AI 失敗）", True, False), ("", False, False)])
def test_text_window_copies_unless_told_it_failed(root, monkeypatch, content, failed, copied):
    got = []
    monkeypatch.setattr(文字辨識.clipboard_win, "set_text", lambda t: got.append(t) or True)
    monkeypatch.setattr(文字辨識.TextWindow, "lift", lambda self: None)
    monkeypatch.setattr(文字辨識.TextWindow, "focus_force", lambda self: None)
    win = 文字辨識.TextWindow(root, content, failed=failed)
    win.withdraw()
    win.destroy()
    assert got == ([content] if copied else [])


def test_callback_after_window_closed_is_silent(root):
    errors, ran = [], []
    root.report_callback_exception = lambda *a: errors.append(a)
    win = tk.Toplevel(root)
    win.withdraw()
    label = tk.Label(win)
    螢幕視窗.after_if_alive(label, 20, lambda: ran.append(1))
    win.destroy()
    pump(root, 0.1)
    assert errors == [] and ran == []
    螢幕視窗.after_if_alive(root, 20, lambda: ran.append(1))
    pump(root, 0.1)
    assert ran == [1]


def test_result_window_tells_when_copy_failed(root, monkeypatch):
    monkeypatch.setattr(text, "copy_final_text", lambda t, watcher: False)
    win = text.ResultWindow(root, "標題", "內容")
    win.withdraw()
    win._copy()
    assert win.copy_btn.cget("text").startswith("✗")


def test_toast_cannot_take_focus(root, monkeypatch):
    monkeypatch.setattr(text, "screen_size", lambda: (-30000, -30000))  # 擺在畫面外，不閃到螢幕
    toast = text.Toast(root, "提示", duration_ms=60000)
    toast.update()
    style = ctypes.windll.user32.GetWindowLongW(ctypes.c_void_p(int(toast.wm_frame(), 16)), -20)
    assert style & 0x08000000 and style & 0x80
    assert toast.state() == "normal"
