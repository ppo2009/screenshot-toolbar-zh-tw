"""送出前把關：實測董事長按 Enter 確定後不到 0.8 秒就送出，字要在這之前改好；Enter 絕對不能不見"""
import os
import sys
import threading
import time
from unittest.mock import Mock

import pytest

sys.path[:0] = [os.path.join(os.path.dirname(__file__), '..'), os.path.join(os.path.dirname(__file__), '..', 'lib')]
import 打字監看 as w  # noqa: E402
import 送出把關 as g  # noqa: E402

KEY = (1, (2,))
SENT = "這個工具依職沒反映"
FIXED = "這個工具一直沒反映"


class NoTimer:
    daemon = False

    def __init__(self, seconds, fn):
        self.seconds, self.fn = seconds, fn

    def start(self):
        pass

    def cancel(self):
        pass


class UI:
    def __init__(self):
        self.field = None
        self.stamp = 0
        self.idle = 0.0  # 正在打字，還沒停手
        self.replaced = []

    def input_stamp(self):
        return self.stamp

    def idle_seconds(self):
        return self.idle

    def modifiers_released(self):
        return True

    def read(self):
        return self.field

    def replace(self, start, end, wrong, right):
        self.replaced.append((wrong, right))
        t = self.field.text
        self.field = self.field._replace(text=t[:start] + right + t[end:])
        return True

    def restore_caret(self):
        pass


def setup(corrector=lambda s: s.replace("依職", "一直")):
    ui = UI()
    sent = []
    gate = g.SendGate(lambda: sent.append(ui.field.text if ui.field else None), lambda: 1, timer=NoTimer)
    watch = w.TypingWatch(ui, corrector, Mock(), gate=gate)
    return ui, sent, gate, watch


def show(ui, watch, text, composing=False):
    ui.field = w.Field(KEY, text, composing, False)
    ui.stamp += 1
    watch.step()


def typed(ui, watch):
    show(ui, watch, "")
    show(ui, watch, SENT, composing=True)


def test_enter_while_composing_passes_quickly_as_commit():
    ui, sent, gate, watch = setup()
    typed(ui, watch)
    assert gate.on_enter() is True
    watch.step()
    assert sent == [SENT] and ui.replaced == []  # 這個 Enter 是確定選字，不能在選字中改字
    assert gate.holding is False


def test_real_habit_enter_enter_fixes_before_send():
    """實測的習慣：選字中 → Enter 確定 → 立刻 Enter 送出；送出去的要是改好的字"""
    ui, sent, gate, watch = setup()
    typed(ui, watch)
    gate.on_enter()
    watch.step()                                    # 第一下：確定
    show(ui, watch, SENT)                           # 確定後讀到的狀態（不一定讀得到，這裡是有讀到的情況）
    assert gate.on_enter() is True                  # 第二下：送出
    ui.stamp += 1
    watch.step()
    assert ui.replaced == [("依職", "一直")]
    assert sent[-1] == FIXED and gate.holding is False


def test_second_enter_before_any_poll_sees_commit():
    """兩下 Enter 太快，第二下時還沒讀到「已確定」：讀的當下才判斷，一樣要改"""
    ui, sent, gate, watch = setup()
    typed(ui, watch)
    gate.on_enter()
    watch.step()
    ui.field = w.Field(KEY, SENT, False, False)
    gate.on_enter()
    watch.step()
    assert ui.replaced == [("依職", "一直")] and sent[-1] == FIXED


def test_composing_flag_stuck_after_commit_still_fixes():
    """23:04:59 實測：按 Enter 確定後，輸入框連續 4 秒都還回報選字中，直到字清空"""
    ui, sent, gate, watch = setup()
    typed(ui, watch)
    gate.on_enter()
    watch.step()                     # 第一下：確定
    time.sleep(0.01)
    gate.on_enter()                  # 過一陣子第二下，狀態還是選字中、字沒變
    ui.stamp += 1
    watch.step()
    assert ui.replaced == [("依職", "一直")] and sent[-1] == FIXED and gate.holding is False


def test_fix_happens_on_pause_after_commit_without_second_enter():
    """確定後停手：不用等送出，字就要改好，看得到"""
    clock_time = [100.0]
    ui = UI()
    ui.idle = 9.0
    gate = g.SendGate(lambda: None, lambda: 1, timer=NoTimer)
    watch = w.TypingWatch(ui, lambda s: s.replace("依職", "一直"), Mock(), clock=lambda: clock_time[0], gate=gate)
    typed(ui, watch)
    gate.on_enter()
    watch.step()
    clock_time[0] += 1
    ui.stamp += 1
    watch.step()
    clock_time[0] += 1
    ui.stamp += 1
    watch.step()
    assert ui.field.text == FIXED


def test_typing_more_after_commit_is_composing_again():
    """確定後又打字：字變了，就是真的在選字，不能動字"""
    ui, sent, gate, watch = setup()
    typed(ui, watch)
    gate.on_enter()
    watch.step()
    longer = SENT + "喔"
    show(ui, watch, longer, composing=True)
    gate.on_enter()
    ui.stamp += 1
    watch.step()
    assert ui.replaced == [] and gate.holding is False


def test_spaces_and_commas_split_phrases():
    import 打字校對 as q
    text = "等我忙玩在說 這個工具一直沒反應，等一下要下在檔案"
    assert [text[a:b].rstrip(" ，") for a, b in q.sentences(text)] == ["等我忙玩在說", "這個工具一直沒反應", "等一下要下在檔案"]


def test_each_phrase_checked_and_fixed_in_place():
    ui, sent, gate, watch = setup(lambda s: s.replace("下在", "下載").replace("依職", "一直"))
    show(ui, watch, "")
    text = "這個工具依職沒反映 等一下要下在檔案"
    show(ui, watch, text, composing=True)
    gate.on_enter()
    watch.step()
    gate.on_enter()
    ui.stamp += 1
    watch.step()
    assert ui.field.text == "這個工具一直沒反映 等一下要下載檔案"


def test_nothing_to_fix_releases_immediately():
    ui, sent, gate, watch = setup(lambda s: s)
    typed(ui, watch)
    gate.on_enter()
    watch.step()
    show(ui, watch, SENT)
    gate.on_enter()
    watch.step()
    assert ui.replaced == [] and len(sent) == 2 and gate.holding is False


def test_pasted_or_english_text_is_never_held():
    ui, sent, gate, watch = setup()
    show(ui, watch, "")
    show(ui, watch, "pasted text")
    assert gate.active is False and gate.on_enter() is False


def test_after_send_gate_is_inactive():
    ui, sent, gate, watch = setup()
    typed(ui, watch)
    gate.on_enter()
    watch.step()
    show(ui, watch, SENT)
    gate.on_enter()
    ui.stamp += 1
    watch.step()
    assert gate.active is False  # 檢查完了，再按 Enter 不攔
    assert gate.on_enter() is False


def test_no_field_releases_enter():
    ui, sent, gate, watch = setup()
    typed(ui, watch)
    ui.field = None
    gate.on_enter()
    watch.step()
    assert len(sent) == 1 and gate.holding is False


def test_corrector_crash_still_releases_enter():
    def boom(s):
        raise RuntimeError("模型壞了")
    ui, sent, gate, watch = setup(boom)
    typed(ui, watch)
    gate.on_enter()
    watch.step()
    show(ui, watch, SENT)
    gate.on_enter()
    try:
        watch.step()
    except RuntimeError:
        pass
    assert gate.holding is False and len(sent) == 2


def test_timeout_releases_enter_when_worker_is_stuck():
    """改字那邊卡死：時間到一定放行，不能吃掉 Enter"""
    sent = []
    gate = g.SendGate(lambda: sent.append(1), lambda: 1, timeout=0.05)
    gate.active = True
    assert gate.on_enter() is True
    time.sleep(0.2)
    assert sent == [1] and gate.holding is False


def test_release_twice_sends_once():
    sent = []
    gate = g.SendGate(lambda: sent.append(1), lambda: 1, timer=NoTimer)
    gate.active = True
    gate.on_enter()
    gate.release()
    gate.release()
    assert sent == [1]


def test_repeat_while_holding_counts_once():
    sent = []
    gate = g.SendGate(lambda: sent.append(1), lambda: 1, timer=NoTimer)
    gate.active = True
    assert gate.on_enter() and gate.on_enter()
    gate.release()
    assert sent == [1]


def test_window_changed_does_not_press_enter_elsewhere():
    windows = iter([1, 2])
    sent = []
    gate = g.SendGate(lambda: sent.append(1), lambda: next(windows), timer=NoTimer)
    gate.active = True
    gate.on_enter()
    gate.release()
    assert sent == []


def test_model_loading_is_not_killed_as_idle(tmp_path):
    """實測抓到的 BUG：提前載入時 last_used 還是 0，閒置檢查把它當閒置關掉，5 分鐘內都起不來"""
    exe, gguf = tmp_path / "x.exe", tmp_path / "x.gguf"
    exe.write_text(""), gguf.write_text("")
    model = w.LocalModel(exe=str(exe), model=str(gguf), port=1)
    killed = []

    class Proc:
        _handle = None

        def terminate(self):
            killed.append(1)

    def fake_popen(*a, **k):
        model.stop_if_idle()  # 模擬另一條執行緒在載入途中做閒置檢查
        return Proc()
    real_popen = w.subprocess.Popen
    states = iter([False, False, True])  # 先看一次、拿到鎖後再看一次、載入後就緒
    model._healthy = lambda: next(states)
    w.subprocess.Popen = fake_popen
    try:
        model.ensure_ready()
        model.stop_if_idle()
    finally:
        w.subprocess.Popen = real_popen
    assert killed == [] and model.proc is not None


def test_stuck_worker_is_reported_once_and_enter_released(tmp_path, monkeypatch):
    log = tmp_path / "紀錄.txt"
    monkeypatch.setattr(w, "LOG_FILE", str(log))
    watcher = w.TypingWatcher(lambda: {}, lambda p: None)
    released = []
    gate = g.SendGate(lambda: released.append(1), lambda: 1, timer=NoTimer)
    gate.active = True
    gate.on_enter()
    watcher._beat = 0.0
    now = [100.0]
    ticks = [0]

    def fake_sleep(_):
        ticks[0] += 1
        if ticks[0] == 3:
            watcher._stop.set()
    watcher._watch_stuck(gate, clock=lambda: now[0], sleep=fake_sleep, limit=30)
    text = log.read_text(encoding="utf-8")
    assert text.count("打字監看卡住") == 1 and "File" in text
    assert released == [1] and gate.active is False


def test_normal_slow_model_is_not_reported_as_stuck(tmp_path, monkeypatch):
    """模型第一次載入要約 25 秒，不能算卡住"""
    log = tmp_path / "紀錄.txt"
    monkeypatch.setattr(w, "LOG_FILE", str(log))
    watcher = w.TypingWatcher(lambda: {}, lambda p: None)
    gate = g.SendGate(Mock(), lambda: 1, timer=NoTimer)
    gate.active = True
    watcher._beat = 100.0

    def fake_sleep(_):
        watcher._stop.set()
    watcher._watch_stuck(gate, clock=lambda: 125.0, sleep=fake_sleep, limit=30)
    assert not log.exists() and gate.active is True


def test_short_phrase_still_checks_dictionary():
    """23:41 實測：「宏框」空格分開只有兩個字，被當太短跳過，連詞庫都沒查"""
    ui = UI()
    ui.idle = 9.0
    asked = []
    gate = g.SendGate(Mock(), lambda: 1, timer=NoTimer)

    def model(s):
        asked.append(s)
        return s
    watch = w.TypingWatch(ui, model, Mock(), gate=gate, quick=lambda s: s.replace("宏框", "紅框"))
    show(ui, watch, "")
    text = "這是一句話 宏框 標出來的問題"
    show(ui, watch, text, composing=True)
    gate.on_enter()
    watch.step()
    gate.on_enter()
    ui.stamp += 1
    watch.step()
    assert "紅框" in ui.field.text and "宏框" not in asked


def test_running_out_of_time_uses_dictionary_only(monkeypatch):
    """Enter 最多留 2 秒：快到時間就不再問模型，不能等字還沒改好就送出"""
    ui = UI()
    ui.idle = 9.0
    asked = []
    gate = g.SendGate(Mock(), lambda: 1, timer=NoTimer)
    monkeypatch.setattr(w, "SEND_MODEL_BUDGET", 0.02)

    def model(s):
        asked.append(s)
        time.sleep(0.05)
        return s
    watch = w.TypingWatch(ui, model, Mock(), gate=gate, quick=lambda s: s.replace("依職", "一直"))
    show(ui, watch, "")
    text = "第一段要問模型 第二段依職沒反應"
    show(ui, watch, text, composing=True)
    gate.on_enter()
    watch.step()
    gate.on_enter()
    ui.stamp += 1
    watch.step()
    assert asked == ["第一段要問模型"] and "一直" in ui.field.text


def test_fix_before_send_is_not_mistaken_for_undo():
    """實機抓到的 BUG：改完一次「依職」就被當成董事長退回，之後同一個錯字都不改"""
    ui, sent, gate, watch = setup()
    show(ui, watch, "")
    show(ui, watch, SENT, composing=True)
    gate.on_enter()
    watch.step()
    gate.on_enter()
    ui.stamp += 1
    watch.step()
    assert watch.rejected == set()
    show(ui, watch, "")
    again = "另一句也依職有問題"
    show(ui, watch, again, composing=True)
    gate.on_enter()
    watch.step()
    gate.on_enter()
    ui.stamp += 1
    watch.step()
    assert ui.field.text == "另一句也一直有問題"


def test_real_undo_is_still_remembered():
    ui, sent, gate, watch = setup()
    show(ui, watch, "")
    show(ui, watch, SENT, composing=True)
    gate.on_enter()
    watch.step()
    gate.on_enter()
    ui.stamp += 1
    watch.step()
    show(ui, watch, SENT)  # 真的按 Ctrl+Z
    assert watch.rejected == {("依職", "一直")}


def test_model_started_only_once_when_two_threads_ask(tmp_path):
    import threading as th
    exe, gguf = tmp_path / "x.exe", tmp_path / "x.gguf"
    exe.write_text(""), gguf.write_text("")
    model = w.LocalModel(exe=str(exe), model=str(gguf), port=1)
    started = []
    state = {"up": False}
    model._healthy = lambda: state["up"]

    def fake_popen(*a, **k):
        started.append(1)
        time.sleep(0.05)
        state["up"] = True
        return Mock(_handle=None)
    real = w.subprocess.Popen
    w.subprocess.Popen = fake_popen
    try:
        threads = [th.Thread(target=model.ensure_ready) for _ in range(3)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
    finally:
        w.subprocess.Popen = real
    assert len(started) == 1


def test_typing_does_not_wait_for_model_starting(tmp_path):
    """11/06 22:42：背景正在載入模型，打字改字跟著等，卡了 53 秒。打字時要馬上放棄、只用詞庫"""
    exe, gguf = tmp_path / "x.exe", tmp_path / "x.gguf"
    exe.write_text(""), gguf.write_text("")
    model = w.LocalModel(exe=str(exe), model=str(gguf), port=1)
    model._healthy = lambda *a: False
    model._start_lock.acquire()  # 背景正在啟動
    try:
        started = time.monotonic()
        try:
            model.chat([], 1)
            raise AssertionError("應該馬上丟出 OSError")
        except OSError as ex:
            assert "正在啟動" in str(ex)
        assert time.monotonic() - started < 0.5
    finally:
        model._start_lock.release()


def test_cold_start_gets_enough_time():
    assert w.LOAD_WAIT >= 60  # 剛開機實測 54 秒


def test_uia_timeout_is_set_when_supported():
    made = []

    class Auto:
        ConnectionTimeout = TransactionTimeout = None

    U = type("U", (), {"CUIAutomation8": "新", "IUIAutomation2": "介面2", "CUIAutomation": "舊", "IUIAutomation": "介面"})

    def create(cls, interface):
        made.append(cls)
        return Auto()
    auto, ok = w.create_uia(U, create)
    assert ok and made == ["新"] and auto.ConnectionTimeout == auto.TransactionTimeout == w.UIA_TIMEOUT_MS


def test_old_windows_falls_back_without_timeout():
    made = []
    U = type("U", (), {"CUIAutomation8": "新", "IUIAutomation2": "介面2", "CUIAutomation": "舊", "IUIAutomation": "介面"})

    def create(cls, interface):
        made.append(cls)
        if cls == "新":
            raise OSError("沒有這個類別")
        return object()
    auto, ok = w.create_uia(U, create)
    assert ok is False and made == ["新", "舊"]


# --- 鍵盤攔截的判斷 ---

def hook(active=True, modifier=False):
    sent = []
    gate = g.SendGate(lambda: sent.append(1), lambda: 1, timer=NoTimer)
    gate.active = active
    return g.KeyboardHook(gate, lambda: modifier), gate


def test_other_keys_never_touched():
    h, gate = hook()
    for vk in (0x41, 0x20, 0x08, 0x09):
        assert h.decide(g.WM_KEYDOWN, vk, 0) is False
    assert gate.holding is False


def test_enter_held_and_its_keyup_swallowed():
    h, gate = hook()
    assert h.decide(g.WM_KEYDOWN, g.VK_RETURN, 0) is True and gate.holding
    assert h.decide(g.WM_KEYUP, g.VK_RETURN, 0) is True
    assert h.decide(g.WM_KEYUP, g.VK_RETURN, 0) is False


def test_our_own_injected_enter_passes():
    h, gate = hook()
    assert h.decide(g.WM_KEYDOWN, g.VK_RETURN, g.LLKHF_INJECTED) is False
    assert gate.holding is False


def test_shift_enter_is_newline_not_send():
    h, gate = hook(modifier=True)
    assert h.decide(g.WM_KEYDOWN, g.VK_RETURN, 0) is False


def test_enter_passes_when_not_typing_chinese():
    h, gate = hook(active=False)
    assert h.decide(g.WM_KEYDOWN, g.VK_RETURN, 0) is False
    assert h.decide(g.WM_KEYUP, g.VK_RETURN, 0) is False


@pytest.mark.integration
def test_real_hook_installs_and_removes():
    """真的裝上再拆掉，確認 64 位元型別正確；不送任何按鍵"""
    errors = []
    gate = g.SendGate(Mock(), lambda: 1, timer=NoTimer)
    h = g.KeyboardHook(gate, lambda: False, errors.append)
    h.start()
    time.sleep(0.2)
    assert errors == [] and h._thread.is_alive()
    h.stop()
    h._thread.join(2)
    assert not h._thread.is_alive()
    assert isinstance(h._thread, threading.Thread)
