"""
文字修正邏輯測試
驗證 find_corrections 和 apply_all 的行為正確性。
"""
import os
import json
import importlib.util

import pytest

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _load_correction_module():
    path = os.path.join(HERE, "文字修正.pyw")
    spec = importlib.util.spec_from_file_location("文字修正", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


_mod = _load_correction_module()
find_corrections = _mod.find_corrections
apply_all = _mod.apply_all


def test_basic_correction():
    """找到兩處已知錯字"""
    rules = {"在一次": "再一次", "以經": "已經"}
    corrections = find_corrections("我以經在一次確認了", rules)
    assert len(corrections) == 2


def test_apply_all():
    """套用修正後字串變為正確寫法"""
    rules = {"在一次": "再一次"}
    text = "請在一次確認"
    corrections = find_corrections(text, rules)
    result = apply_all(text, corrections)
    assert result == "請再一次確認"


def test_no_correction_needed():
    """沒有符合規則時回傳空清單"""
    rules = {"在一次": "再一次"}
    corrections = find_corrections("這句話沒有問題", rules)
    assert corrections == []


def test_overlapping_not_doubled():
    """兩條重疊規則只匹配一條（位置不重疊保護）"""
    rules = {"再一次確認": "再確認一次", "再一次": "再次"}
    text = "請再一次確認"
    corrections = find_corrections(text, rules)
    assert len(corrections) == 1


def test_apply_partial():
    """apply_all 只套用傳入的子集，未傳入的維持原樣"""
    rules = {"在一次": "再一次", "以經": "已經"}
    text = "我以經在一次確認了"
    all_corrections = find_corrections(text, rules)
    assert len(all_corrections) == 2
    # 只套用第一條
    result = apply_all(text, [all_corrections[0]])
    assert "已經" in result
    # 第二條沒套用，原文維持
    assert "在一次" in result


def test_real_dict_loads():
    """修正詞庫.json 能讀取，且已知詞條存在"""
    dict_path = os.path.join(HERE, "修正詞庫.json")
    if not os.path.exists(dict_path):
        pytest.skip("這台還沒有自己的修正詞庫（新電腦第一次開工具列才會建）；範例詞庫由 test_first_run_dict 測")
    with open(dict_path, encoding="utf-8-sig") as f:  # 跟工具一樣的讀法：詞庫視窗存檔會帶 BOM
        data = json.load(f)
    rules = {k: v for k, v in data.items() if not k.startswith("_")}
    assert "在一次" in rules
    assert rules["在一次"] == "再一次"
    assert "以經" in rules
    assert rules["以經"] == "已經"


def test_real_dict_correction():
    """用真實詞庫修正一段常見錯字文字"""
    dict_path = os.path.join(HERE, "修正詞庫.json")
    if not os.path.exists(dict_path):
        pytest.skip("這台還沒有自己的修正詞庫（新電腦第一次開工具列才會建）；範例詞庫由 test_first_run_dict 測")
    with open(dict_path, encoding="utf-8-sig") as f:  # 跟工具一樣的讀法：詞庫視窗存檔會帶 BOM
        data = json.load(f)
    rules = {k: v for k, v in data.items() if not k.startswith("_")}
    text = "我以經確認了，請在一次嘗試"
    corrections = find_corrections(text, rules)
    result = apply_all(text, corrections)
    assert "已經" in result
    assert "再一次" in result
