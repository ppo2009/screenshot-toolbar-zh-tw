"""2026-11-15 把執行時會被寫入的全域變數收進物件（保哥反模式：會產生副作用的共用全域狀態）。
最後一項會掃整個專案：以後有人再加全域可寫狀態，測試就會擋下來"""
import ast
import glob
import importlib.util
import json
import os
import sys
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

ROOT = os.path.join(os.path.dirname(__file__), '..')
sys.path[:0] = [ROOT, os.path.join(ROOT, 'lib')]
import 打字校對  # noqa: E402


def load(name, file):
    spec = importlib.util.spec_from_file_location(name, os.path.join(ROOT, file))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


shot = load("截圖_no_global", "工具列.py")
text_tool = load("文字修正_no_global", "文字修正.pyw")
tablet = load("平板打字工具_no_global", "平板打字工具.pyw")


# ── 工具列：記過的錯存在工具列自己身上 ──

def test_log_once_is_per_toolbar(monkeypatch):
    lines = []
    monkeypatch.setattr(shot, "log", lines.append)
    a, b = SimpleNamespace(), SimpleNamespace()
    boom = OSError("壞了")
    shot.log_once(a, "擺放工具列", boom)
    shot.log_once(a, "擺放工具列", boom)       # 同一個工具列、同一種錯：只記一次
    shot.log_once(a, "工具列快速檢查", boom)    # 不同地方：照記
    shot.log_once(b, "擺放工具列", boom)       # 另一個工具列有自己的紀錄
    assert len(lines) == 3
    assert not hasattr(shot, "_logged_once")


# ── 詞表：誰用誰保管 ──

def test_word_list_loads_once_and_keeps_its_own_path(tmp_path, monkeypatch):
    first, second = tmp_path / "一.txt", tmp_path / "二.txt"
    first.write_text("駭客 100\n", encoding="utf-8")
    second.write_text("反映 1670\n", encoding="utf-8")
    calls = []
    real = 打字校對.load_words
    monkeypatch.setattr(打字校對, "load_words", lambda path=None: calls.append(path) or real(path))
    a, b = 打字校對.WordList(str(first)), 打字校對.WordList(str(second))
    assert a.get() == {"駭客": 100} and a.get() == {"駭客": 100}
    assert b.get() == {"反映": 1670}  # 以前全域快取：第二個路徑拿到的還是第一個的詞表
    assert calls == [str(first), str(second)]
    assert not hasattr(打字校對, "_WORDS")


def test_guard_uses_the_word_list_it_is_given():
    words = {"駭客": 100}
    assert 打字校對.guard("他是駭客", "他是黑客", words) == "他是駭客"
    assert 打字校對.guard("他是駭客", "他是黑客") == "他是黑客"  # 沒給詞表：照舊只看音近


# ── 剪貼簿監看器：誰要複製就交進來 ──

def test_copy_final_text_tells_the_given_watcher(monkeypatch):
    monkeypatch.setattr(text_tool.clipboard_win, "set_text", lambda t: True)
    watcher = Mock()
    assert text_tool.copy_final_text("確認過的字", watcher) is True
    watcher.leave_alone.assert_called_once_with("確認過的字")
    assert text_tool.copy_final_text("沒有監看器也能複製") is True
    assert not hasattr(text_tool, "_active_watcher")


# ── 平板打字工具：送出編號由視窗自己數 ──

def test_tablet_request_id_comes_from_caller(monkeypatch):
    sent = []

    class Resp:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self):
            return json.dumps({"result": {"content": [{"text": "OK"}]}}).encode()

    def fake_urlopen(req, timeout):
        sent.append(json.loads(req.data))
        return Resp()
    monkeypatch.setattr(tablet.urllib.request, "urlopen", fake_urlopen)  # 不連到平板
    assert tablet.call_inject("你好", False, 7) == "OK"
    assert sent[0]["id"] == 7
    assert not hasattr(tablet, "_req_id")


# ── 平板分析代理：每日花費由 app 保管，換日從 0 算 ──

def test_daily_cost_resets_on_new_day():
    flask = pytest.importorskip("flask")  # noqa: F841
    import analysis_proxy as A
    day = ["2026-11-15"]
    cost = A.DailyCost(day=lambda: day[0])
    cost.add(1.5)
    cost.add(0.5)
    assert cost.total() == 2.0
    day[0] = "2026-11-16"
    assert cost.total() == 0.0
    cost.add(0.25)
    assert cost.total() == 0.25
    assert isinstance(A.app.daily_cost, A.DailyCost) and not hasattr(A, "_daily_cost")


# ── 守門：整個專案不能再有執行時會被寫入的全域變數 ──

def _runtime_written_globals(path):
    tree = ast.parse(open(path, encoding="utf-8").read())
    found = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Global):
            found.append(f"{os.path.basename(path)}:{node.lineno} global {', '.join(node.names)}")
    for node in tree.body:
        target = value = None
        if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name):
            target, value = node.targets[0].id, node.value
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            target, value = node.target.id, node.value
        mutable = isinstance(value, (ast.Dict, ast.List, ast.Set)) or (
            isinstance(value, ast.Call) and getattr(value.func, "id", "") in ("dict", "list", "set", "defaultdict"))
        if not mutable:
            continue
        for m in ast.walk(tree):
            written = (isinstance(m, ast.Subscript) and isinstance(m.ctx, ast.Store) and getattr(m.value, "id", "") == target) \
                or (isinstance(m, ast.Call) and isinstance(m.func, ast.Attribute) and getattr(m.func.value, "id", "") == target
                    and m.func.attr in ("append", "add", "update", "pop", "clear", "setdefault", "extend", "remove", "discard"))
            if written:
                found.append(f"{os.path.basename(path)}:{node.lineno} {target} 執行時會被寫入")
                break
    return found


def test_no_runtime_written_globals_in_project():
    files = glob.glob(os.path.join(ROOT, "*.py")) + glob.glob(os.path.join(ROOT, "*.pyw"))
    problems = [p for f in sorted(files) for p in _runtime_written_globals(f)]
    assert problems == [], "全域可寫狀態要收進物件（保哥反模式）：" + "；".join(problems)
