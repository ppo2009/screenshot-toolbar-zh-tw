"""
剪貼簿測試（clipboard_win.py）
2026-10-25 董事長回報：AI 結果按 Ctrl+V 貼出來不是修好的句子。原因是 Tk 的 clipboard_clear 在這台電腦
會 access violation，文字修正舊的 ctypes 版本又沒宣告型別（64 位元位址被截斷）。
這裡用真的 Windows 剪貼簿測試，測完把原本的內容放回去。
"""
import os
import re
import subprocess
import sys

import pytest

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
import clipboard_win  # noqa: E402

pytestmark = pytest.mark.integration  # 整個檔都會碰真的 Windows（保哥建議第 4 條）


@pytest.fixture(autouse=True)
def keep_user_clipboard():
    saved = clipboard_win.get_text()
    yield
    if saved is not None:
        clipboard_win.set_text(saved)


def _other_program_reads() -> str:
    """模擬使用者在別的程式按 Ctrl+V：用另一個程序讀剪貼簿"""
    return subprocess.run(
        ["powershell", "-NoProfile", "-Command",
         "[Console]::OutputEncoding=[Text.Encoding]::UTF8; Get-Clipboard -Raw"],
        capture_output=True, text=True, encoding="utf-8", timeout=30).stdout.rstrip("\r\n")


def test_round_trip_chinese_and_newlines():
    text = "我已經再一次確認過了\n第二行 English 123"
    assert clipboard_win.set_text(text) is True
    assert clipboard_win.get_text() == text


def test_other_program_sees_what_we_wrote():
    """寫進去的內容，別的程式（Ctrl+V）真的讀得到"""
    assert clipboard_win.set_text("AI 結果：您好，明天三點開會")
    assert _other_program_reads() == "AI 結果：您好，明天三點開會"


def test_content_survives_after_our_process_exits():
    """寫完程式就結束，剪貼簿內容還在（Tk 的延遲交付做不到）"""
    code = ("import sys; sys.path.insert(0, r'%s'); import clipboard_win; "
            "sys.exit(0 if clipboard_win.set_text('程序結束後還在') else 1)") % HERE
    assert subprocess.run([sys.executable, "-I", "-c", code], timeout=30).returncode == 0
    assert clipboard_win.get_text() == "程序結束後還在"


def test_long_text():
    text = "長" * 20000
    assert clipboard_win.set_text(text)
    assert clipboard_win.get_text() == text


@pytest.mark.parametrize("name", ["工具列.py", "文字修正.pyw"])
def test_tools_do_not_use_tk_clipboard(name):
    """兩個工具都不准再用 Tk 的剪貼簿（clipboard_clear／append／get）"""
    src = open(os.path.join(HERE, name), encoding="utf-8").read()
    assert not re.search(r"\.clipboard_(clear|append|get)\(", src)
