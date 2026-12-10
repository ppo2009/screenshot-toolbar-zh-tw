"""打字時自動改錯字：什麼時候該改、什麼時候絕對不能動（董事長 2026-11-04）"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'lib'))
import 打字校對 as q  # noqa: E402
import 打字監看 as w  # noqa: E402
import pytest

KEY = (1, (2,))
SENT = "等我忙完在說"
FIXED = "等我忙完再說"


class FakeUI:
    def __init__(self):
        self.field = None
        self.stamp = 0
        self.idle = 9.0
        self.replaced = []
        self.caret_restored = 0
        self.mods_free = True
        self.on_read_after_check = None

    def input_stamp(self):
        return self.stamp

    def idle_seconds(self):
        return self.idle

    def modifiers_released(self):
        return self.mods_free

    def read(self):
        return self.field

    def replace(self, start, end, wrong, right):
        self.replaced.append((start, end, wrong, right))
        text = self.field.text
        self.field = self.field._replace(text=text[:start] + right + text[end:])
        return True

    def restore_caret(self):
        self.caret_restored += 1


class Clock:
    t = 100.0

    def __call__(self):
        return self.t


def make(corrector=lambda s: s.replace("在說", "再說")):
    ui, clock, told = FakeUI(), Clock(), []
    return ui, clock, told, w.TypingWatch(ui, corrector, told.append, clock=clock)


def show(ui, watch, text, composing=False, selection=False, key=KEY):
    ui.field = w.Field(key, text, composing, selection)
    ui.stamp += 1
    watch.step()


def settle(ui, clock, watch, seconds=1.0):
    clock.t += seconds
    watch.step()


def typed_with_ime(ui, clock, watch, text=SENT):
    show(ui, watch, "")
    show(ui, watch, text, composing=True)
    show(ui, watch, text)


def test_fixes_after_ime_commit_and_pause():
    ui, clock, told, watch = make()
    typed_with_ime(ui, clock, watch)
    settle(ui, clock, watch)
    assert ui.field.text == FIXED
    assert ui.replaced == [(4, 5, "在", "再")]
    assert told == [[("在", "再")]]
    assert ui.caret_restored == 1


def test_never_touches_while_composing():
    ui, clock, told, watch = make()
    show(ui, watch, "")
    show(ui, watch, SENT, composing=True)
    settle(ui, clock, watch, 30)
    assert ui.replaced == [] and ui.field.text == SENT


def test_waits_for_pause():
    ui, clock, told, watch = make()
    typed_with_ime(ui, clock, watch)
    settle(ui, clock, watch, 0.2)
    assert ui.replaced == []


def test_still_pressing_keys_blocks_fix():
    ui, clock, told, watch = make()
    typed_with_ime(ui, clock, watch)
    ui.idle = 0.1
    settle(ui, clock, watch)
    assert ui.replaced == []


def test_pasted_text_without_ime_is_left_alone():
    ui, clock, told, watch = make()
    show(ui, watch, "")
    show(ui, watch, SENT)
    settle(ui, clock, watch)
    assert ui.replaced == []


def test_text_already_there_when_focus_arrives_is_left_alone():
    ui, clock, told, watch = make()
    show(ui, watch, SENT)
    show(ui, watch, SENT, composing=True)
    show(ui, watch, SENT)
    settle(ui, clock, watch)
    assert ui.replaced == []


def test_only_new_sentence_is_checked():
    seen = []

    def corrector(s):
        seen.append(s)
        return s
    ui, clock, told, watch = make(corrector)
    show(ui, watch, "原本就在的舊句子。")
    new = "原本就在的舊句子。今天要去開會"
    show(ui, watch, new, composing=True)
    show(ui, watch, new)
    settle(ui, clock, watch)
    assert seen == ["今天要去開會"]


def test_no_field_or_password_read_as_none_resets():
    ui, clock, told, watch = make()
    typed_with_ime(ui, clock, watch)
    ui.field = None
    ui.stamp += 1
    watch.step()
    settle(ui, clock, watch)
    assert ui.replaced == []


def test_selection_blocks_fix():
    ui, clock, told, watch = make()
    show(ui, watch, "")
    show(ui, watch, SENT, composing=True)
    show(ui, watch, SENT, selection=True)
    settle(ui, clock, watch)
    assert ui.replaced == []


def test_typing_during_model_thinking_cancels_then_retries():
    ui, clock, told = FakeUI(), Clock(), []

    def corrector(s):
        ui.stamp += 1  # 模型想的時候又按了鍵
        return s.replace("在說", "再說")
    watch = w.TypingWatch(ui, corrector, told.append, clock=clock)
    typed_with_ime(ui, clock, watch)
    settle(ui, clock, watch)
    assert ui.replaced == []
    settle(ui, clock, watch)
    assert watch.dirty is True  # 還要等下一次停手，不會把這句當成檢查過


def test_cancel_keeps_old_sentences_untouched():
    ui, clock, told = FakeUI(), Clock(), []
    seen = []

    def corrector(s):
        seen.append(s)
        ui.stamp += 1
        return s.replace("在說", "再說")
    watch = w.TypingWatch(ui, corrector, told.append, clock=clock)
    show(ui, watch, "舊句子不能動喔。")
    text = "舊句子不能動喔。等我忙完在說"
    show(ui, watch, text, composing=True)
    show(ui, watch, text)
    settle(ui, clock, watch)
    settle(ui, clock, watch)
    assert "舊句子不能動喔" not in seen


def test_modifier_held_cancels_fix():
    ui, clock, told, watch = make()
    typed_with_ime(ui, clock, watch)
    ui.mods_free = False
    settle(ui, clock, watch)
    assert ui.replaced == []


def test_undo_is_not_fixed_again():
    ui, clock, told, watch = make()
    typed_with_ime(ui, clock, watch)
    settle(ui, clock, watch)
    assert ui.field.text == FIXED
    show(ui, watch, SENT)  # 董事長按 Ctrl+Z 改回來
    settle(ui, clock, watch)
    assert ui.field.text == SENT and len(ui.replaced) == 1


def test_idle_does_not_read_field():
    ui, clock, told, watch = make()
    reads = []
    ui.read = lambda: reads.append(1) or ui.field
    ui.field = w.Field(KEY, "", False, False)
    watch.step()
    count = len(reads)
    for _ in range(5):
        watch.step()
    assert len(reads) == count


def test_undone_fix_is_not_repeated_when_typing_continues():
    ui, clock, told, watch = make()
    typed_with_ime(ui, clock, watch)
    settle(ui, clock, watch)
    assert ui.field.text == FIXED
    show(ui, watch, SENT)  # Ctrl+Z 退回
    longer = SENT + "好不好"
    show(ui, watch, longer, composing=True)  # 接著打字，句子變長
    show(ui, watch, longer)
    settle(ui, clock, watch)
    assert ui.field.text == longer and len(ui.replaced) == 1


def test_other_fix_still_works_after_one_was_undone():
    ui, clock, told, watch = make(lambda s: s.replace("在說", "再說").replace("以經", "已經"))
    typed_with_ime(ui, clock, watch)
    settle(ui, clock, watch)
    show(ui, watch, SENT)
    longer = SENT + "。我以經好了"
    show(ui, watch, longer, composing=True)
    show(ui, watch, longer)
    settle(ui, clock, watch)
    assert ui.field.text == SENT + "。我已經好了"


def test_failed_replace_is_not_reported_as_fixed():
    ui, clock, told, watch = make()
    ui.replace = lambda *a: False
    typed_with_ime(ui, clock, watch)
    settle(ui, clock, watch)
    assert told == [] and watch.undo_text is None


# --- 故障測試 ---

@pytest.mark.slow
def test_model_failure_waits_before_retry(tmp_path):
    clock = Clock()
    exe, gguf = tmp_path / "x.exe", tmp_path / "x.gguf"
    exe.write_text(""), gguf.write_text("")
    model = w.LocalModel(exe=str(exe), model=str(gguf), port=1, clock=clock)
    model.retry_at = clock.t + 100
    started = []
    real = w.subprocess.Popen
    w.subprocess.Popen = lambda *a, **k: started.append(a)
    try:
        try:
            model.chat([], 1)
            raise AssertionError("應該丟出 OSError")
        except OSError:
            pass
    finally:
        w.subprocess.Popen = real
    assert started == []


@pytest.mark.integration
def test_model_dies_when_toolbar_is_killed():
    """工具列被強制結束時，模型不能留著佔記憶體"""
    import subprocess
    import time
    tool = os.path.join(os.path.dirname(__file__), '..')
    lib = os.path.join(tool, 'lib')
    code = (f"import sys,subprocess,time;sys.path[:0]=[{tool!r},{lib!r}];import 打字監看 as w;"
            "c=subprocess.Popen([sys.executable,'-c','import time;time.sleep(60)'],creationflags=0x08000000);"
            "j=w.tie_to_parent(c);print(c.pid,bool(j),flush=True);time.sleep(60)")
    parent = subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE, text=True,
                              creationflags=subprocess.CREATE_NO_WINDOW)
    pid, tied = parent.stdout.readline().split()
    assert tied == "True"
    parent.kill()
    parent.wait()
    time.sleep(0.5)
    alive = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/NH"], capture_output=True, text=True,
                           creationflags=subprocess.CREATE_NO_WINDOW).stdout
    assert pid not in alive


def test_quick_off_on_keeps_running(monkeypatch):
    import threading
    import time
    runs = []
    watcher = w.TypingWatcher(lambda: {}, lambda p: None)

    def fake_run():
        runs.append(1)
        while not watcher._stop.is_set():
            time.sleep(0.01)
    monkeypatch.setattr(watcher, "_run", fake_run)
    monkeypatch.setattr(watcher.model, "stop", lambda: None)
    watcher.start()
    time.sleep(0.05)
    watcher.stop()
    watcher.start()
    time.sleep(0.05)
    assert watcher._thread.is_alive() and len(runs) == 2
    watcher.stop()
    assert isinstance(watcher._thread, threading.Thread)


def test_dictionary_words_that_are_real_need_context():
    for word in ("部會", "畚箕", "重典", "看步道", "上船"):
        assert q.is_real_word(word)
    assert q.apply_sure_rules("行政部會首長", {"部會": "不會"}) == "行政部會首長"


# --- 把關 ---

def test_guard_keeps_homophone_only():
    assert q.guard("等我忙完在說", "等我忙完再說") == "等我忙完再說"
    assert q.guard("這艘船已經上船完畢", "這艘船已經上船完成") == "這艘船已經上船完畢"  # 不同音
    assert q.guard("價錢太桂了", "價格太貴了") == "價錢太貴了"                        # 只收同音那處


def test_guard_rejects_length_change_and_ignores_final_punctuation():
    assert q.guard("她今天心情不太好", "她今天心情不太好了") == "她今天心情不太好"
    assert q.guard("今天天氣很好", "今天天氣很好。") == "今天天氣很好"
    assert q.guard("這個價隔是多少", "這個價格是多少？") == "這個價格是多少"


def test_guard_rejects_variant_form_and_latin():
    assert q.guard("客戶下週回覆", "客戶下周回覆") == "客戶下週回覆"
    assert q.guard("請把 API 放好", "請把 APK 放好") == "請把 API 放好"


def test_real_words_need_model_sure_rules_do_not():
    rules = {"在說": "再說", "部見了": "不見了"}
    assert q.correct_sentence("工具列部見了", rules) == "工具列不見了"
    assert q.correct_sentence("他在說話", rules) == "他在說話"  # 沒有模型就不動


def test_model_error_falls_back_to_sure_rules():
    def broken(messages, n):
        raise OSError("模型沒開")
    assert q.correct_sentence("工具列部見了", {"部見了": "不見了"}, broken) == "工具列不見了"
    assert q.correct_sentence("工具列部見了", {"部見了": "不見了"}, lambda m, n: "x") == "工具列不見了"


def test_real_word_rule_needs_both_answers():
    answers = iter(["B", "B", "他在說話", "他在說話"])
    assert q.correct_sentence("他在說話", {"在說": "再說"}, lambda m, n: next(answers)) == "他在說話"
    answers2 = iter(["B", "A", "他再說話", "他再說話"])
    assert q.correct_sentence("他在說話", {"在說": "再說"}, lambda m, n: next(answers2)) == "他再說話"


def test_sentences_keep_positions_and_skip_long():
    text = "第一句。第二句\n" + "長" * 200
    assert [text[a:b] for a, b in q.sentences(text)] == ["第一句。", "第二句\n"]


def test_changes_positions():
    assert q.changes("等我在說", "等我再說") == [(2, 3, "再")]
    assert q.changes("甲", "甲乙") == []


# --- 模型程序與紀錄 ---

def test_model_missing_means_no_chat(tmp_path):
    model = w.LocalModel(exe=str(tmp_path / "無.exe"), model=str(tmp_path / "無.gguf"), port=1)
    assert model.available() is False


def test_only_pairs_are_written(tmp_path):
    path = tmp_path / "紀錄.txt"
    w.write_pairs([("在", "再")], str(path))
    assert path.read_text(encoding="utf-8").endswith("在→再\n")


def test_big_model_port_is_not_used():
    assert w.MODEL_PORT not in (18080, 18081)
    src = open(w.__file__, encoding="utf-8").read()
    assert '"-ngl", "0"' in src


# --- 程式優先於城市（董事長 2026-11-05）---

RULES = {"城市": "程式"}


def test_typing_prefers_program():
    assert q.apply_sure_rules("這個城市要改", RULES) == "這個程式要改"
    assert q.apply_sure_rules("截圖城市", RULES) == "截圖程式"


def test_real_city_phrases_kept():
    for text in ("台灣的大城市", "這座城市很美", "城市規劃", "都市更新"):
        assert q.apply_sure_rules(text, RULES) == text


def test_copy_does_not_change_city():
    assert "城市" not in q.sure_rules(RULES)



# --- 原本就成詞的字，模型不准改（2026-11-06：駭客→黑客、反映→反印）---

WORDS = {"駭客": 100, "反映": 1670, "到會": 97, "甚麼": 0, "一直": 6917}


def test_model_cannot_change_a_real_word():
    assert q.guard("他是駭客", "他是黑客", WORDS) == "他是駭客"
    assert q.guard("我有反映過", "我有反印過", WORDS) == "我有反映過"


def test_model_can_still_fix_non_words():
    assert q.guard("工具依職沒反應", "工具一直沒反應", WORDS) == "工具一直沒反應"
    assert q.guard("你要甚麼", "你要什麼", WORDS) == "你要什麼"  # 「甚麼」詞頻 0，不算常用詞


def test_missing_word_list_keeps_old_behaviour(tmp_path):
    assert q.load_words(str(tmp_path / "沒有.txt")) == {}
    assert q.WordList(str(tmp_path / "沒有.txt")).get() == {}
    assert q.guard("他是駭客", "他是黑客") == "他是黑客"
