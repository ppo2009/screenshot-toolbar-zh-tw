"""新電腦第一次開：沒有自己的修正詞庫，就從範例複製一份（2026-11-15，為了公開分享；規格第 10 節第 9 條）"""
import importlib.util
import json
import os
import sys
from types import SimpleNamespace

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
spec = importlib.util.spec_from_file_location("截圖_first_run_dict", os.path.join(ROOT, "工具列.py"))
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)
text_spec = importlib.util.spec_from_file_location("文字修正_first_run_dict", os.path.join(ROOT, "文字修正.pyw"))
text = importlib.util.module_from_spec(text_spec)
text_spec.loader.exec_module(text)
import 打字校對  # noqa: E402

SAMPLE = os.path.join(ROOT, "修正詞庫_範例.json")


def _sample_rules():
    with open(SAMPLE, encoding="utf-8-sig") as f:
        return {k: v for k, v in json.load(f).items() if not k.startswith("_")}


def test_missing_dict_is_copied_from_sample(tmp_path, monkeypatch):
    logs = []
    monkeypatch.setattr(mod, "log", logs.append)
    target = tmp_path / "修正詞庫.json"
    assert mod.ensure_dict_file(str(target), SAMPLE) is True
    assert target.read_bytes() == open(SAMPLE, "rb").read()
    assert len(logs) == 1


def test_existing_dict_is_left_alone(tmp_path, monkeypatch):
    monkeypatch.setattr(mod, "log", lambda text: None)
    target = tmp_path / "修正詞庫.json"
    target.write_text('{"我的詞": "我的對"}', encoding="utf-8")
    assert mod.ensure_dict_file(str(target), SAMPLE) is False
    assert target.read_text(encoding="utf-8") == '{"我的詞": "我的對"}'  # 錯字學習加的詞不能被範例蓋掉


def test_missing_sample_does_not_stop_the_toolbar(tmp_path, monkeypatch):
    logs = []
    monkeypatch.setattr(mod, "log", logs.append)
    target = tmp_path / "修正詞庫.json"
    assert mod.ensure_dict_file(str(target), str(tmp_path / "沒有範例.json")) is False
    assert not target.exists() and len(logs) == 1


def test_main_prepares_dict_before_building_toolbar(monkeypatch):
    order = []
    monkeypatch.setattr(mod, "claim_single_instance", lambda mutex_exists: ("ok", 0))
    monkeypatch.setattr(mod, "ensure_dict_file", lambda: order.append("詞庫"))
    monkeypatch.setattr(mod, "Toolbar", lambda: order.append("工具列") or SimpleNamespace(mainloop=lambda: order.append("執行")))
    monkeypatch.setattr(mod, "黑盒子", SimpleNamespace(install=lambda name, app: None))
    mod.main()
    assert order == ["詞庫", "工具列", "執行"]


def test_sample_loads_like_the_tool_does():
    rules = _sample_rules()
    assert len(rules) >= 15 and all(isinstance(v, str) and v for v in rules.values())


def test_sample_fixes_common_typos():
    sure = 打字校對.sure_rules(_sample_rules())
    for wrong, right in (("我迫不急待想試", "我迫不及待想試"), ("大家再接再勵", "大家再接再厲"), ("用ＬＩＮＥ傳", "用LINE傳")):
        assert text.apply_all(wrong, text.find_corrections(wrong, sure)) == right


def test_sample_never_breaks_normal_sentences():
    """範例裡的錯字不能出現在常見的正確句子裡（「以經」會把「所以經過」改錯，所以不放）"""
    rules = _sample_rules()
    for sentence in ("所以經過這次", "工作完成了", "可以解決", "我正在確認", "他身體不適", "他在說話", "現在見面",
                     "在一次會議上", "既使用了也沒用", "去看步道", "全部見了", "這是正式的文件", "正在做這件事"):
        assert text.apply_all(sentence, text.find_corrections(sentence, rules)) == sentence, sentence
