"""這台電腦自己的路徑放在 本機設定.json，不寫死在程式裡（2026-11-15，為了公開分享；規格第 13 節第 9 條）"""
import json
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
import 本機設定  # noqa: E402

# 平板專用、不公開的兩支，還是寫死本機路徑（規格第 13 節第 9 條）
TABLET_ONLY = {"analysis_proxy.py", "平板打字工具.pyw"}


def test_missing_file_uses_defaults(tmp_path):
    s = 本機設定.load(str(tmp_path / "沒有這個檔.json"))
    assert s == 本機設定.DEFAULTS
    assert s["金鑰檔"] == os.path.join(本機設定.HERE, ".env")
    assert s["打字模型程式"] == "" and s["字幕Python"] == ""  # 預設留空＝這台沒有，功能先不開


def test_file_overrides_known_text_items_only(tmp_path):
    f = tmp_path / "本機設定.json"
    f.write_text(json.dumps({"金鑰檔": r"E:\我的\.env", "不認識的項目": "x", "打字模型檔": 123}), encoding="utf-8")
    logs = []
    s = 本機設定.load(str(f), log=logs.append)
    assert s["金鑰檔"] == r"E:\我的\.env"
    assert "不認識的項目" not in s
    assert s["打字模型檔"] == ""  # 不是文字就用預設，並記下來
    assert len(logs) == 1 and "打字模型檔" in logs[0]


def test_broken_file_falls_back_and_logs(tmp_path):
    f = tmp_path / "本機設定.json"
    f.write_text("{寫到一半", encoding="utf-8")
    logs = []
    assert 本機設定.load(str(f), log=logs.append) == 本機設定.DEFAULTS
    assert len(logs) == 1 and "本機設定.json" in logs[0]


def test_not_an_object_falls_back(tmp_path):
    f = tmp_path / "本機設定.json"
    f.write_text("[1, 2]", encoding="utf-8")
    logs = []
    assert 本機設定.load(str(f), log=logs.append) == 本機設定.DEFAULTS
    assert logs


def test_settings_cannot_be_changed_at_runtime():
    try:
        本機設定.設定["金鑰檔"] = "x"
    except TypeError:
        return
    raise AssertionError("設定要唯讀，不能變成執行時被寫入的全域狀態")


def test_modules_take_paths_from_settings():
    code = ("import sys; sys.path[:0] = [{root!r}, {lib!r}]\n"
            "import 本機設定 as S, claude_ai, yt_digest, 打字校對, 錯字學習, 打字監看, 錄影\n"
            "s = S.設定\n"
            "assert claude_ai.ENV_FILE == s['金鑰檔'] and yt_digest.ENV_FILE == s['金鑰檔']\n"
            "assert claude_ai.LEDGER_FILE == s['AI花費帳本']\n"
            "assert yt_digest.NOTE_DIR == s['YouTube筆記資料夾']\n"
            "assert 打字校對.WORD_LIST == s['注音詞表'] == 錯字學習.WORD_LIST\n"
            "assert 打字監看.MODEL_EXE == s['打字模型程式'] and 打字監看.MODEL_FILE == s['打字模型檔']\n"
            "assert 錄影.SUBTITLE_PYTHON == s['字幕Python'] and 錄影.SUBTITLE_MODELS == s['字幕模型資料夾']\n"
            "assert 錄影.FFMPEG_CANDIDATES[0].endswith(r'bin\\ffmpeg.exe')\n"
            "assert (s['ffmpeg'] in 錄影.FFMPEG_CANDIDATES) == bool(s['ffmpeg'])\n"
            "print('ok')").format(root=ROOT, lib=os.path.join(ROOT, "lib"))
    r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, encoding="utf-8", timeout=60,
                       creationflags=subprocess.CREATE_NO_WINDOW)  # 另開程序：conftest 換掉的值不影響這裡
    assert r.stdout.strip() == "ok", r.stderr


def test_no_hard_coded_machine_paths_in_program():
    pattern = re.compile(r"""r?["'](?:C:\\\\?Users\\\\?|D:\\\\?AI\\\\?)""")
    problems = []
    for name in sorted(os.listdir(ROOT)):
        if not name.endswith((".py", ".pyw")) or name in TABLET_ONLY:
            continue
        with open(os.path.join(ROOT, name), encoding="utf-8") as f:
            for no, line in enumerate(f, 1):
                if pattern.search(line):
                    problems.append(f"{name}:{no}")
    assert problems == [], "這台電腦才有的路徑要寫進 本機設定.json：" + "、".join(problems)


def test_file_saved_with_bom_still_works(tmp_path):
    """記事本、PowerShell 存的 UTF-8 可能多一個 BOM，以前整份設定會被忽略（踩坑 88）"""
    path = tmp_path / "本機設定.json"
    path.write_text('{"ffmpeg": "D:/x.exe"}', encoding="utf-8-sig")
    assert 本機設定.load(str(path), log=lambda t: None)["ffmpeg"] == "D:/x.exe"
