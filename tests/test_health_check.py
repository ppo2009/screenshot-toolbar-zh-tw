"""健檢.py（2026-12-08）：只讀的環境健檢，壞掉的每一種情況都要報 FAIL；規格第 13 節第 11 條"""
import json
import os
import subprocess
import sys
from types import SimpleNamespace

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..'))
import 健檢  # noqa: E402

NOW = 1_800_000_000.0


def make_tool(tmp_path, beat=None, files=健檢.FILES, packages=健檢.LIB_PACKAGES):
    tmp_path.mkdir(parents=True, exist_ok=True)
    for name in files:
        (tmp_path / name).write_text("x", encoding="utf-8")
    for pkg in packages:
        (tmp_path / "lib" / pkg).mkdir(parents=True)
        (tmp_path / "lib" / pkg / "__init__.py").write_text("", encoding="utf-8")
    if beat is not None:
        (tmp_path / "工具列心跳_截圖.json").write_text(json.dumps(beat), encoding="utf-8")
    return tmp_path


def checks(tmp_path, settings=None, ffmpeg="ffmpeg.exe", task_ok=True):
    run = lambda args, **kw: SimpleNamespace(returncode=0 if task_ok else 1)  # noqa: E731
    return {name: (status, detail) for name, status, detail in
            健檢.run_checks(str(tmp_path), settings or {}, lambda: ffmpeg, run, lambda: NOW)}


ALIVE = {"clean": False, "ts": NOW - 30, "time": "12/08 20:00:00", "mb": 72}


def test_everything_fine_passes(tmp_path):
    result = checks(make_tool(tmp_path, ALIVE))
    assert all(status == "OK" for status, _ in result.values()), result


def test_missing_lib_package_and_file_fail(tmp_path):
    result = checks(make_tool(tmp_path, ALIVE, files=("截圖.pyw",), packages=("PIL",)))
    assert result["lib 裡有 comtypes"][0] == "FAIL"
    assert result["檔案 工具列.py"][0] == "FAIL" and result["檔案 截圖.pyw"][0] == "OK"


def test_settings_paths(tmp_path):
    tool = make_tool(tmp_path, ALIVE)
    result = checks(tool, {"注音詞表": str(tool / "沒有.txt"), "字幕Python": "", "AI花費帳本": str(tool / "帳本.csv"),
                           "金鑰檔": str(tool / "截圖.pyw")})
    assert result["本機設定「注音詞表」"][0] == "FAIL"
    assert result["本機設定「字幕Python」"][0] == "SKIP"   # 留空＝這台沒這個功能，不是錯
    assert result["本機設定「AI花費帳本」"][0] == "SKIP"  # 第一次用才建
    assert result["本機設定「金鑰檔」"][0] == "OK"


def test_publish_switch_is_not_a_path(tmp_path):
    tool = make_tool(tmp_path, ALIVE)
    assert checks(tool, {"自動發布": "是"})["本機設定「自動發布」"] == ("OK", "開")
    assert "關" in checks(tool, {"自動發布": "否"})["本機設定「自動發布」"][1]


def test_no_ffmpeg_or_task_fails(tmp_path):
    result = checks(make_tool(tmp_path, ALIVE), ffmpeg=None, task_ok=False)
    assert result["找得到 ffmpeg（錄影要用）"][0] == "FAIL"
    assert result[f"開機排程「{健檢.TASK_NAME}」"][0] == "FAIL"


def test_toolbar_not_alive_cases(tmp_path):
    assert checks(make_tool(tmp_path / "a"))["工具列活著"][0] == "FAIL"                                   # 沒有心跳檔
    assert checks(make_tool(tmp_path / "b", dict(ALIVE, ts=NOW - 600)))["工具列活著"][0] == "FAIL"        # 10 分鐘沒心跳
    assert checks(make_tool(tmp_path / "c", dict(ALIVE, clean=True)))["工具列活著"][0] == "FAIL"           # 已正常結束
    old = dict(ALIVE)
    del old["ts"]
    assert "舊版" in checks(make_tool(tmp_path / "d", old))["工具列活著"][1]


def test_task_query_does_not_open_a_window(tmp_path):
    seen = []
    健檢.run_checks(str(make_tool(tmp_path, ALIVE)), {}, lambda: "ff",
                    lambda args, **kw: seen.append(kw) or SimpleNamespace(returncode=0), lambda: NOW)
    assert seen[0]["creationflags"] & subprocess.CREATE_NO_WINDOW


def test_real_machine_check_runs_and_prints_verdict():
    # 不管誰來跑都要照 UTF-8 輸出：12/08 在快速測試（沒設 PYTHONIOENCODING）裡失敗，手動跑（有設）卻會過，
    # 原因是導到管線時 Windows 預設用 Big5。這裡故意拿掉這兩個設定來跑
    env = {k: v for k, v in os.environ.items() if k not in ("PYTHONIOENCODING", "PYTHONUTF8")}
    out = subprocess.run([sys.executable, os.path.join(HERE, '..', '健檢.py')], capture_output=True, text=True,
                         encoding="utf-8", timeout=60, env=env, creationflags=subprocess.CREATE_NO_WINDOW)
    lines = (out.stdout or "").strip().splitlines()
    assert lines and lines[-1] in ("健檢： PASS", "健檢： FAIL"), f"代碼 {out.returncode}\n{out.stdout}\n{out.stderr}"
