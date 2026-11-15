"""2026-11-14 照四原則整理時找到的兩個問題：踩坑 61（對話回覆被截斷沒提示）、踩坑 62（詞庫工具只備份第一次）"""
import hashlib
import json
import os
import struct
import sys

import pytest

sys.path[:0] = [os.path.join(os.path.dirname(__file__), '..'), os.path.join(os.path.dirname(__file__), '..', 'lib')]
import claude_ai  # noqa: E402
import patch_ime_corrections as P  # noqa: E402


def fake_post(text, stop="end_turn"):
    return lambda body, key: {"content": [{"type": "text", "text": text}], "stop_reason": stop}


# ── 踩坑 61 ──

def test_chat_marks_truncated_reply():
    out = claude_ai.chat([{"role": "user", "content": "x"}], "k", post=fake_post("前半段", "max_tokens"),
                         counter=lambda: None)
    assert out.startswith("前半段") and out.endswith(claude_ai.CHAT_TRUNCATED_NOTE)


def test_chat_complete_reply_unchanged():
    out = claude_ai.chat([{"role": "user", "content": "x"}], "k", post=fake_post("完整回答"), counter=lambda: None)
    assert out == "完整回答"


def test_rewrite_still_refuses_truncated_reply():
    """原地潤稿那邊照舊：被截斷就報錯、原文不動（踩坑 42）"""
    with pytest.raises(claude_ai.AIError, match="截斷"):
        claude_ai.rewrite_text("潤稿", "原文", "k", post=fake_post("前半段", "max_tokens"), counter=lambda: None,
                               modes={"潤稿": "x"})


def test_empty_reply_is_error_in_both():
    for call in (lambda: claude_ai.chat([], "k", post=fake_post(""), counter=lambda: None),
                 lambda: claude_ai.rewrite_text("潤稿", "原文", "k", post=fake_post(""), counter=lambda: None,
                                                modes={"潤稿": "x"})):
        with pytest.raises(claude_ai.AIError, match="沒有回傳內容"):
            call()


# ── 踩坑 62 ──

PHONE = {"在": 101, "再": 101, "試": 202, "以": 303, "已": 303, "經": 404, "作": 505, "做": 505}


def sha(path):
    return hashlib.sha256(open(path, "rb").read()).hexdigest()


def test_every_write_keeps_a_backup_of_the_version_before(tmp_path, monkeypatch, capsys):
    dat = tmp_path / "TCHFTL.DAT"
    monkeypatch.setattr(P, "TCHFTL", str(dat))
    data = bytearray(P.HEADER + 20 * P.RECORD)
    words = list(PHONE)
    struct.pack_into("<I", data, 0x0C, len(words))
    struct.pack_into("<I", data, 0x18, P.HEADER + 20 * P.RECORD)
    for i, w in enumerate(words):
        data[P.HEADER + i * P.RECORD:P.HEADER + (i + 1) * P.RECORD] = P.make_record([(ord(w), PHONE[w])])
    dat.write_bytes(bytes(data))
    versions = []
    for n, rules in enumerate(({"以經": "已經"}, {"作做": "做作"}, {"在試": "再試"}), 1):
        j = tmp_path / f"r{n}.json"
        j.write_text(json.dumps(rules, ensure_ascii=False), encoding="utf-8")
        versions.append(sha(dat))  # 這次寫之前的樣子
        monkeypatch.setattr(sys, "argv", ["patch_ime_corrections.py", str(j)])
        P.main()
    backups = {sha(p) for p in tmp_path.iterdir() if ".bak" in p.name}
    assert set(versions) <= backups, "每一次寫之前的版本都要留得住（同一秒連跑也一樣）"
    assert sha(str(dat) + ".bak") == versions[0], "第一次的原檔一直留在 .bak"
