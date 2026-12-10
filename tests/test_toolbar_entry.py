"""工具列本體搬到可以 import 的 工具列.py，截圖.pyw 只剩啟動入口（保哥建議第 5 條，2026-11-15）"""
import os
import runpy
import sys
import tkinter as tk

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [HERE, os.path.join(HERE, "lib")]
import 工具列  # noqa: E402

ENTRY = os.path.join(HERE, "截圖.pyw")


def test_toolbar_module_can_be_imported():
    assert issubclass(工具列.Toolbar, tk.Tk)
    assert callable(工具列.main)


def test_entry_only_starts_the_toolbar():
    src = open(ENTRY, encoding="utf-8").read()
    assert "工具列.main()" in src
    assert "class " not in src and "def " not in src   # 程式都在 工具列.py，入口不放邏輯
    assert len(src.splitlines()) < 25


def test_running_entry_calls_main_once(monkeypatch):
    calls = []
    monkeypatch.setattr(工具列, "main", lambda: calls.append(1))
    runpy.run_path(ENTRY, run_name="__main__")
    assert calls == [1]


def test_importing_entry_does_not_start_anything(monkeypatch):
    """被當成模組載入（例如測試）時不能開工具列"""
    calls = []
    monkeypatch.setattr(工具列, "main", lambda: calls.append(1))
    runpy.run_path(ENTRY, run_name="截圖_entry_probe")
    assert calls == []


def test_main_keeps_single_instance_and_black_box():
    src = open(os.path.join(HERE, "工具列.py"), encoding="utf-8").read()
    body = src[src.index("def main("):]
    assert "claim_single_instance(" in body and '黑盒子.install("截圖", app)' in body and "app.mainloop()" in body
