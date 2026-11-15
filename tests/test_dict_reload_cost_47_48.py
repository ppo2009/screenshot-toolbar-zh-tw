"""踩坑 47：讀詞庫剛好讀到寫一半的檔案，自動改錯字換成空詞庫，要等詞庫再被改一次才恢復
踩坑 48：算 API 花費出錯（用量欄位是 null）時，已付費的 AI 結果被當成失敗"""
import importlib.util
import json
import os
import sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
import claude_ai  # noqa: E402

spec = importlib.util.spec_from_file_location("文字修正_47", os.path.join(HERE, "文字修正.pyw"))
text_mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(text_mod)


def _panel(rules, stamp):
    panel = object.__new__(text_mod.TextPanel)
    panel.__dict__.update(_rules=rules, _rules_time=stamp)
    return panel


def test_half_written_dict_keeps_old_rules_and_retries(tmp_path, monkeypatch):
    path = tmp_path / "修正詞庫.json"
    monkeypatch.setattr(text_mod, "DICT_FILE", str(path))
    path.write_text('{"以經": "已', encoding="utf-8")       # 記事本存到一半
    os.utime(path, (1000, 1000))
    panel = _panel({"以經": "已經"}, stamp=500)
    assert text_mod.TextPanel._current_rules(panel) == {"以經": "已經"}   # 修前：變成 {}
    path.write_text(json.dumps({"以經": "已經", "在見": "再見"}), encoding="utf-8")
    os.utime(path, (1000, 1000))                             # 時間一樣（同一秒寫完）也要重讀
    assert text_mod.TextPanel._current_rules(panel) == {"以經": "已經", "在見": "再見"}


def test_empty_dict_file_is_still_respected(tmp_path, monkeypatch):
    """自我檢查：詞庫真的被清空（合法的 {}）要照用，不能當成讀失敗"""
    path = tmp_path / "修正詞庫.json"
    monkeypatch.setattr(text_mod, "DICT_FILE", str(path))
    path.write_text("{}", encoding="utf-8")
    panel = _panel({"以經": "已經"}, stamp=None)
    assert text_mod.TextPanel._current_rules(panel) == {}


def test_null_cache_usage_does_not_break_cost():
    usage = {"input_tokens": 1000, "output_tokens": 500,
             "cache_creation_input_tokens": None, "cache_read_input_tokens": None}
    assert claude_ai.cost_usd("claude-sonnet-5-5", usage) > 0


def test_ledger_error_never_fails_the_ai_call(tmp_path, monkeypatch):
    ledger = tmp_path / "帳本.csv"
    ledger.write_text("", encoding="utf-8")
    monkeypatch.setattr(claude_ai, "cost_usd", lambda m, u: 1 / 0)
    claude_ai.record_cost("claude-sonnet-5-5", {}, path=str(ledger))   # 修前：ZeroDivisionError 往外丟
