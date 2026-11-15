"""黑盒子：工具列怎麼結束都要分得出來；黑盒子自己出錯不能影響工具列"""
import json
import os
import subprocess
import sys
import textwrap
import tkinter as tk

import pytest

HERE = os.path.join(os.path.dirname(__file__), '..')
sys.path.insert(0, HERE)
import 黑盒子  # noqa: E402

CHILD = textwrap.dedent("""
    import sys, tkinter as tk
    sys.path.insert(0, {here!r})
    import 黑盒子
    box = 黑盒子.BlackBox("測試", {log!r}, {beat!r})
    root = tk.Tk()
    root.overrideredirect(True)
    root.geometry("+-30000+-30000")
    box.start()
    box.watch(root)
    root.update()
    print(int(root.wm_frame(), 16), flush=True)
    {action}
    root.mainloop()
""")


def _run(tmp_path, action):
    log, beat = str(tmp_path / "log.txt"), str(tmp_path / "beat.json")
    code = CHILD.format(here=HERE, log=log, beat=beat, action=action)
    return subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=30,
                          creationflags=subprocess.CREATE_NO_WINDOW), log, beat


def _read(path):
    return open(path, encoding="utf-8").read()


@pytest.mark.integration
def test_alt_f4_or_close_message_is_recorded(tmp_path):
    action = ("import ctypes; from ctypes import wintypes; u=ctypes.windll.user32;"
              "u.PostMessageW.argtypes=[wintypes.HWND,wintypes.UINT,wintypes.WPARAM,wintypes.LPARAM];"
              "u.PostMessageW(int(root.wm_frame(),16),0x0010,0,0)")
    _, log, beat = _run(tmp_path, action)
    text = _read(log)
    assert "收到關閉訊息" in text and "視窗被關閉" in text and "程式正常結束" in text
    assert json.load(open(beat, encoding="utf-8"))["clean"] is True


@pytest.mark.integration
def test_menu_exit_has_no_close_message(tmp_path):
    _, log, _ = _run(tmp_path, "root.after(50, root.destroy)")
    text = _read(log)
    assert "視窗被關閉" in text and "收到關閉訊息" not in text


@pytest.mark.integration
def test_button_error_is_recorded_and_tool_keeps_running(tmp_path):
    action = "root.after(10, lambda: 1/0); root.after(200, root.destroy)"
    result, log, _ = _run(tmp_path, action)
    assert "畫面事件錯誤" in _read(log) and "ZeroDivisionError" in _read(log)
    assert result.returncode == 0


@pytest.mark.integration
def test_force_kill_is_noticed_on_next_start(tmp_path):
    log, beat = str(tmp_path / "log.txt"), str(tmp_path / "beat.json")
    code = CHILD.format(here=HERE, log=log, beat=beat, action="")
    child = subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE, text=True,
                             creationflags=subprocess.CREATE_NO_WINDOW)
    child.stdout.readline()
    child.kill()
    child.wait()
    assert "程式正常結束" not in _read(log)
    box = 黑盒子.BlackBox("測試", log, beat)
    box._check_last_run()
    assert "上次沒有留下結束紀錄" in _read(log)


@pytest.mark.integration
def test_native_crash_is_written(tmp_path):
    """真的原生當機：下次啟動時把最後的原生例外寫進黑盒子，標成可能跟結束有關"""
    # ctypes.string_at(0) 會被 ctypes 接住變成 OSError，不是真的當機；_sigsegv 才是真的原生當機
    result, log, beat = _run(tmp_path, "import faulthandler; faulthandler._sigsegv()")
    assert result.returncode != 0
    黑盒子.BlackBox("測試", log, beat)._check_last_run()
    text = _read(log)
    assert "上次沒正常結束，最後的原生例外" in text
    assert "Fatal Python error" in text or "Windows fatal exception" in text


@pytest.mark.integration
def test_handled_native_exception_is_not_reported_as_crash(tmp_path):
    """踩坑 40：已被接住、程式照常在跑的原生例外，不能在黑盒子裡寫成「fatal exception」誤導成當機"""
    action = "import ctypes\ntry:\n    ctypes.string_at(16)\nexcept OSError:\n    pass\nroot.after(50, root.destroy)"
    result, log, beat = _run(tmp_path, action)
    assert result.returncode == 0
    assert "fatal exception" not in _read(log)            # 跑的當下不寫進黑盒子
    黑盒子.BlackBox("測試", log, beat)._check_last_run()   # 下次啟動才整理
    text = _read(log)
    assert "已被接住的原生例外（程式照常在跑，不是當機）" in text and "上次沒有留下結束紀錄" not in text


def test_clean_exit_is_not_reported_as_vanished(tmp_path):
    log, beat = str(tmp_path / "log.txt"), str(tmp_path / "beat.json")
    with open(beat, "w", encoding="utf-8") as f:
        json.dump({"clean": True, "time": "x", "mb": 1}, f)
    黑盒子.BlackBox("測試", log, beat)._check_last_run()
    assert not os.path.exists(log)


def test_bad_paths_do_not_break_the_tool(tmp_path):
    bad = str(tmp_path / "沒有這個資料夾" / "x.txt")
    box = 黑盒子.BlackBox("測試", bad, bad)
    box.write("不會出錯")
    box._save_beat()
    box._check_last_run()


def test_corrupt_heartbeat_is_ignored(tmp_path):
    beat = tmp_path / "beat.json"
    beat.write_text("{壞掉", encoding="utf-8")
    黑盒子.BlackBox("測試", str(tmp_path / "log.txt"), str(beat))._check_last_run()


def test_heartbeat_keeps_going(tmp_path):
    root = tk.Tk()
    root.withdraw()
    try:
        # 心跳檔放暫存資料夾：os.devnull + ".beat" 在 Windows 11 是一般檔名，會在專案根目錄留下 nul.beat（踩坑 59）
        box = 黑盒子.BlackBox("測試", str(tmp_path / "log.txt"), str(tmp_path / "beat.json"))
        scheduled = []
        root.after = lambda ms, fn, *a: scheduled.append((ms, fn))
        box._beat(root)
        assert box.beats == 1 and scheduled == [(60000, box._beat)]
    finally:
        del root.after
        root.destroy()


def test_memory_reading_works():
    assert 黑盒子.memory_mb() > 0


def test_toolbar_installs_it():
    src = open(os.path.join(HERE, "工具列.py"), encoding="utf-8").read()
    assert "黑盒子.install(" in src and "app.mainloop()" in src
