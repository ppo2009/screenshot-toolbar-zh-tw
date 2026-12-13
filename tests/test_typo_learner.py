"""自動記錄錯字、補進詞庫：絕對不能把對的字寫成錯字規則（董事長 2026-11-05）"""
import datetime
import json
import os
import sys
from unittest.mock import Mock

import pytest

sys.path[:0] = [os.path.join(os.path.dirname(__file__), '..'), os.path.join(os.path.dirname(__file__), '..', 'lib')]
import 打字監看 as w  # noqa: E402
import 錯字學習 as L  # noqa: E402

WORDS = {"一直", "沒反應", "工具", "下載", "在說", "下在", "忙完", "完成", "重點"}
KEY = (1, (2,))


@pytest.fixture
def learner(tmp_path):
    d = tmp_path / "詞庫.json"
    d.write_text(json.dumps({"_說明": "x", "以經": "已經"}, ensure_ascii=False), encoding="utf-8-sig")
    return L.TypoLearner(lambda: None, Mock(), dict_file=str(d), state_file=str(tmp_path / "狀態.json"),
                         backup_dir=str(tmp_path / "備份"), words_loader=lambda: WORDS)


def rules_in(learner):
    return json.load(open(learner.dict_file, encoding="utf-8-sig"))


def test_rule_uses_neighbours():
    assert L.rule_from_change("工具依職沒", "工具一直沒", 2, 4) == ("具依職沒", "具一直沒")
    assert L.rule_from_change("依職", "一直", 0, 2) == ("依職", "一直")
    assert L.rule_from_change("A依職B", "A一直B", 1, 3) == ("依職", "一直")


def test_covered_by_word():
    assert L.covered_by_word("工具一直沒", 2, 4, WORDS)
    assert not L.covered_by_word("甲乙丙丁", 1, 2, WORDS)


@pytest.mark.parametrize("wrong,right,ok", [
    ("依職", "一直", True),
    ("在說", "再說", False),     # 錯的那段本身是正常詞：不能看到就改
    ("下在", "下載", False),
    ("以經", "已經", False),     # 已經有了
    ("畢成", "畢完", False),     # 不同音
    ("工具", "工具", False),     # 沒改
    ("ab", "cd", False),         # 不是中文
    ("依", "一", False),         # 太短容易誤傷
    ("依職啊", "一直", False),   # 長度不同
])
def test_safe_rule(wrong, right, ok):
    assert L.safe_rule(wrong, right, WORDS, {"以經": "已經"}) is ok


def test_learned_rule_cannot_contain_a_real_word():
    """11/06 自動學到「到會錢→到匯錢」：「到會」是常用詞，這種不能學"""
    words = {"到會": 97, "匯錢": 22, "一直": 6917}
    assert L.safe_rule("到會錢", "到匯錢", words, {}) is False
    assert L.safe_rule("依職", "一直", words, {}) is True


def test_no_word_list_means_never_auto_add():
    assert L.safe_rule("依職", "一直", None, {}) is False


def test_blocked_rule_never_added():
    assert L.safe_rule("依職", "一直", WORDS, {}, blocked=["依職"]) is False


def test_self_fix_added_to_dictionary(learner, monkeypatch):
    monkeypatch.setattr(L, "typed_today", lambda state: [])
    learner.self_fixed("依職", "一直")
    assert learner.scan(None) == {"依職": "一直"}
    assert rules_in(learner)["依職"] == "一直" and rules_in(learner)["以經"] == "已經"
    assert rules_in(learner)["_說明"] == "x"
    learner.notify.assert_called_once_with("✓ 自動補進 1 個錯字")
    assert learner.pending == []


def test_dictionary_backed_up_before_write(learner, monkeypatch, tmp_path):
    monkeypatch.setattr(L, "typed_today", lambda state: [])
    learner.self_fixed("依職", "一直")
    learner.scan(None)
    backups = os.listdir(tmp_path / "備份")
    assert len(backups) == 1
    assert "依職" not in json.load(open(tmp_path / "備份" / backups[0], encoding="utf-8-sig"))


def test_nothing_found_does_not_touch_dictionary(learner, monkeypatch):
    monkeypatch.setattr(L, "typed_today", lambda state: [])
    before = os.path.getmtime(learner.dict_file)
    assert learner.scan(None) == {}
    assert os.path.getmtime(learner.dict_file) == before


def test_scan_requires_model_to_agree(learner, monkeypatch):
    monkeypatch.setattr(L, "typed_today", lambda state: ["這個工具依職沒反應"])
    monkeypatch.setattr(L.keys_win, "idle_seconds", lambda: 99)
    # 兩次都選原句：不算錯字
    answers = iter(["這個工具一直沒反應", "這個工具一直沒反應", "A", "B"])
    assert learner.scan(lambda m, n: next(answers)) == {}


def test_scan_adds_when_model_agrees(learner, monkeypatch):
    monkeypatch.setattr(L, "typed_today", lambda state: ["這個工具依職沒反應"])
    monkeypatch.setattr(L.keys_win, "idle_seconds", lambda: 99)
    answers = iter(["這個工具一直沒反應", "這個工具一直沒反應", "B", "A"])
    assert learner.scan(lambda m, n: next(answers)) == {"具依職沒": "具一直沒"}


def test_model_error_skips_sentence_without_crash(learner, monkeypatch):
    monkeypatch.setattr(L, "typed_today", lambda state: ["這個工具依職沒反應"])
    monkeypatch.setattr(L.keys_win, "idle_seconds", lambda: 99)

    def broken(m, n):
        raise OSError("模型沒開")
    assert learner.scan(broken) == {}


def test_word_list_missing_saves_nothing_user_typed(learner, monkeypatch):
    """沒有詞表就不學，也不能把使用者改過的字（可能是密碼）存進狀態檔；舊檔留下的要清掉（踩坑 89）"""
    monkeypatch.setattr(L, "typed_today", lambda state: [])
    learner.words_loader = lambda: None
    learner._save_state({"candidates": {"OldPass1": "OldPass2"}})
    learner.self_fixed("依職", "一直")
    learner.self_fixed("Secret12", "Secret34")
    assert learner.scan(None) == {}
    assert "依職" not in rules_in(learner)
    saved = open(L.STATE_FILE, encoding="utf-8").read()
    assert "Secret" not in saved and "OldPass" not in saved and "依職" not in saved


def make_transcript(path, lines):
    with open(path, "w", encoding="utf-8") as f:
        for line in lines:
            f.write(json.dumps(line, ensure_ascii=False) + "\n")


def message(text, ts="2026-11-05T01:00:00+08:00", **kw):
    return {"type": "user", "timestamp": ts, "message": {"content": text}, **kw}


def test_typed_today_reads_only_new_short_user_text(tmp_path):
    root = tmp_path / "projects"
    root.mkdir()
    path = root / "a.jsonl"
    make_transcript(path, [
        message("今天打的字"),
        message("昨天打的字", ts="2026-11-03T01:00:00+08:00"),
        message("<command>不是打的</command>"),
        message("很長" * 100),
        message("系統訊息", isMeta=True),
        {"type": "assistant", "timestamp": "2026-11-05T01:00:00+08:00", "message": {"content": "助理說的"}},
        message("english only"),
    ])
    state = {}
    today = datetime.date(2026, 11, 5)
    assert L.typed_today(state, str(root), today) == ["今天打的字"]
    assert L.typed_today(state, str(root), today) == []  # 已經讀過不重讀
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(message("又打一句"), ensure_ascii=False) + "\n")
    assert L.typed_today(state, str(root), today) == ["又打一句"]


def test_half_written_last_line_is_read_next_time(tmp_path):
    root = tmp_path / "projects"
    root.mkdir()
    path = root / "a.jsonl"
    line = json.dumps(message("完整一句"), ensure_ascii=False)
    tail = json.dumps(message("還沒寫完"), ensure_ascii=False)
    path.write_text(line + "\n" + tail[:20], encoding="utf-8")
    state = {}
    today = datetime.date(2026, 11, 5)
    assert L.typed_today(state, str(root), today) == ["完整一句"]
    path.write_text(line + "\n" + tail + "\n", encoding="utf-8")
    assert L.typed_today(state, str(root), today) == ["還沒寫完"]


def test_state_has_no_sentences(learner, monkeypatch, tmp_path):
    root = tmp_path / "projects"
    root.mkdir()
    make_transcript(root / "a.jsonl", [message("不能存下來的句子內容", ts=datetime.datetime.now().astimezone().isoformat())])
    monkeypatch.setattr(L, "TRANSCRIPTS", str(root))
    monkeypatch.setattr(L.keys_win, "idle_seconds", lambda: 99)
    monkeypatch.setattr(L, "typed_today", lambda state, r=str(root): L.__dict__["_orig"](state, r))
    monkeypatch.setitem(L.__dict__, "_orig", L.__dict__.get("_orig") or TYPED)
    learner.scan(lambda m, n: "不能存下來的句子內容")
    assert "不能存下來" not in open(learner.state_file, encoding="utf-8").read()


TYPED = L.typed_today


def test_big_transcript_reads_only_the_tail(tmp_path, monkeypatch):
    root = tmp_path / "projects"
    root.mkdir()
    path = root / "a.jsonl"
    monkeypatch.setattr(L, "MAX_READ", 400)
    old = json.dumps(message("很早以前打的"), ensure_ascii=False)
    new = json.dumps(message("最後打的一句"), ensure_ascii=False)
    path.write_text((old + "\n") * 50 + new + "\n", encoding="utf-8")
    state = {}
    found = L.typed_today(state, str(root), datetime.date(2026, 11, 5))
    assert "最後打的一句" in found
    assert state["offsets"][str(path)] == path.stat().st_size
    assert L.typed_today(state, str(root), datetime.date(2026, 11, 5)) == []


# --- 打字監看偵測自己改字 ---

class UI:
    def __init__(self):
        self.field, self.stamp, self.idle = None, 0, 9.0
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


def typed(watch, ui, clock, text):
    for composing in (True, False):
        ui.field = w.Field(KEY, text, composing, False)
        ui.stamp += 1
        watch.step()
    clock[0] += 2
    ui.stamp += 1
    watch.step()


def test_self_correction_is_reported():
    ui, clock, seen = UI(), [100.0], []
    watch = w.TypingWatch(ui, lambda s: s, Mock(), clock=lambda: clock[0])
    watch.on_self_fix = lambda old, new: seen.append((old, new))
    ui.field = w.Field(KEY, "", False, False)
    watch.step()
    typed(watch, ui, clock, "工具依職沒反應")
    typed(watch, ui, clock, "工具一直沒反應")
    assert seen == [("工具依職沒反應", "工具一直沒反應")]


def test_tool_own_fix_is_not_reported_as_self_fix():
    ui, clock, seen = UI(), [100.0], []
    watch = w.TypingWatch(ui, lambda s: s.replace("依職", "一直"), Mock(), clock=lambda: clock[0])
    watch.on_self_fix = lambda old, new: seen.append((old, new))
    ui.field = w.Field(KEY, "", False, False)
    watch.step()
    typed(watch, ui, clock, "工具依職沒反應")
    assert ui.field.text == "工具一直沒反應" and seen == []
    typed(watch, ui, clock, "工具一直沒反應喔")
    assert seen == []
