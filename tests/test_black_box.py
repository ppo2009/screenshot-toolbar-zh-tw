"""黑盒子：工具列怎麼結束都要分得出來；黑盒子自己出錯不能影響工具列"""
import json
import os
import subprocess
import sys
import textwrap
import time
import tkinter as tk
from types import SimpleNamespace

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


def _dump(threads=6, frames=8, current=3):
    """仿 faulthandler 的格式：例外代碼一行，接著每條執行緒一段，Current thread 夾在中間"""
    lines = ["Windows fatal exception: code 0x80040155", ""]
    for t in range(threads):
        lines.append(("Current thread" if t == current else "Thread") + f" 0x{t:08x} [Thread-{t}] (most recent call first):")
        lines += [f'  File "程式{t}.py", line {n} in 函式{t}_{n}' for n in range(frames)]
        lines.append("")
    return "\n".join(lines)


def test_long_native_dump_keeps_the_exception_code(tmp_path):
    """11/25 09:47 那筆只留最後 40 行，最重要的例外代碼那行被截掉，看不出是哪一種例外（2026-12-02）"""
    log = tmp_path / "log.txt"
    box = 黑盒子.BlackBox("測試", str(log), str(tmp_path / "beat.json"))
    with open(box.native_path, "w", encoding="utf-8") as f:
        f.write("Windows fatal exception: code 0xc0000005\n\n舊的一次\n\n" + _dump())
    box._report_native(clean=False)
    text = log.read_text(encoding="utf-8")
    assert "code 0x80040155" in text and "0xc0000005" not in text  # 最後那一次的代碼，不是更早那次
    assert '程式3.py", line 0 in 函式3_0' in text and '程式3.py", line 7' in text  # 碰到例外的那條執行緒整段都在
    assert len(text.splitlines()) <= 42


def test_short_native_dump_is_kept_whole(tmp_path):
    log = tmp_path / "log.txt"
    box = 黑盒子.BlackBox("測試", str(log), str(tmp_path / "beat.json"))
    with open(box.native_path, "w", encoding="utf-8") as f:
        f.write(_dump(threads=2, frames=3, current=0))
    box._report_native(clean=False)
    text = log.read_text(encoding="utf-8")
    assert "code 0x80040155" in text and '程式1.py", line 2' in text


# --- 上次沒留下結束紀錄時，自己查系統紀錄說清楚原因（2026-12-02）-------------------------------------
# 11/24～12/01 有 5 筆「上次沒有留下結束紀錄」，每筆都要人工查系統事件才知道：4 筆是正常關機或重開、1 筆是整台斷電，
# 沒有一筆是工具列自己掉的。黑盒子應該自己說清楚，不要每次都寫「被強制結束、原生當機、電腦當機斷電或重開機」
LAST = 1796092626.0  # 2026/12/01 10:37:06（台灣時間）＝ 02:37:06 UTC


def test_gap_explained_as_shutdown_when_shutdown_follows_last_beat():
    why = 黑盒子.explain_gap(LAST, [(1074, LAST + 40), (6006, LAST + 50)])  # 實測心跳到關機紀錄差 28～40 秒
    assert "關機或重開" in why and "不是工具列的問題" in why


def test_gap_explained_as_power_loss():
    why = 黑盒子.explain_gap(LAST, [(41, LAST + 780), (6008, LAST + 815)])  # 斷電的紀錄要等下次開機才寫
    assert "當機或斷電" in why and "不是工具列的問題" in why


def test_gap_with_no_system_event_blames_the_toolbar():
    assert "工具列自己不見了" in 黑盒子.explain_gap(LAST, [])


def test_toolbar_gone_long_before_shutdown_is_not_excused():
    """工具列 10:37 就不見、電腦到傍晚才關機：不能說成「跟著關機結束」"""
    why = 黑盒子.explain_gap(LAST, [(1074, LAST + 6 * 3600)])
    assert "工具列先不見了" in why and "不是工具列的問題" not in why


def test_unknown_when_system_log_cannot_be_read():
    assert 黑盒子.explain_gap(LAST, None) == 黑盒子.GAP_UNKNOWN


SAMPLE_XML = ("<Event><System><Provider Name='EventLog'/><EventID Qualifiers='32768'>6006</EventID>"
              "<TimeCreated SystemTime='2026-12-01T02:37:56.3192812Z'/></System></Event>"
              "<Event><System><Provider Name='User32'/><EventID Qualifiers='32768'>1074</EventID>"
              "<TimeCreated SystemTime='2026-12-01T02:37:46.7358554Z'/></System></Event>")


def test_system_events_are_read_and_sorted():
    calls = []

    def run(args, **kw):
        calls.append((args, kw))
        return SimpleNamespace(returncode=0, stdout=SAMPLE_XML.encode("utf-8"))
    events = 黑盒子.system_events_since(LAST, run=run)
    assert events == [(1074, LAST + 40), (6006, LAST + 50)]
    args, kw = calls[0]
    assert args[:3] == ["wevtutil", "qe", "System"] and "2026-12-01T02:37:06" in args[3]
    assert kw["creationflags"] & subprocess.CREATE_NO_WINDOW and kw["timeout"] <= 5  # 不跳視窗、不拖慢開機


@pytest.mark.parametrize("run", [
    lambda *a, **k: SimpleNamespace(returncode=5, stdout=b""),
    lambda *a, **k: (_ for _ in ()).throw(OSError("沒有 wevtutil")),
    lambda *a, **k: (_ for _ in ()).throw(subprocess.TimeoutExpired("wevtutil", 5))])
def test_system_events_failure_is_none(run):
    assert 黑盒子.system_events_since(LAST, run=run) is None


def test_next_start_writes_the_reason(tmp_path, monkeypatch):
    log, beat = tmp_path / "log.txt", tmp_path / "beat.json"
    beat.write_text(json.dumps({"clean": False, "time": "12/01 10:37:06", "mb": 91, "ts": LAST}), encoding="utf-8")
    monkeypatch.setattr(黑盒子, "system_events_since", lambda ts: [(1074, ts + 40)])
    黑盒子.BlackBox("測試", str(log), str(beat))._check_last_run()
    text = log.read_text(encoding="utf-8")
    assert "上次沒有留下結束紀錄：最後活著 12/01 10:37:06" in text and "不是工具列的問題" in text


def test_old_heartbeat_without_time_stamp_keeps_old_wording(tmp_path, monkeypatch):
    log, beat = tmp_path / "log.txt", tmp_path / "beat.json"
    beat.write_text(json.dumps({"clean": False, "time": "x", "mb": 1}), encoding="utf-8")
    monkeypatch.setattr(黑盒子, "system_events_since", lambda ts: 1 / 0)  # 不該去查
    黑盒子.BlackBox("測試", str(log), str(beat))._check_last_run()
    assert 黑盒子.GAP_UNKNOWN in log.read_text(encoding="utf-8")


def test_heartbeat_has_time_stamp(tmp_path):
    box = 黑盒子.BlackBox("測試", str(tmp_path / "log.txt"), str(tmp_path / "beat.json"))
    box._save_beat()
    assert abs(json.load(open(box.beat_path, encoding="utf-8"))["ts"] - time.time()) < 60


@pytest.mark.integration
def test_real_system_log_query_works():
    """這台電腦真的查得到（查詢語法沒寫錯、不需要系統管理員）"""
    assert isinstance(黑盒子.system_events_since(time.time() - 3600), list)


def test_memory_reading_works():
    assert 黑盒子.memory_mb() > 0


def test_toolbar_installs_it():
    src = open(os.path.join(HERE, "工具列.py"), encoding="utf-8").read()
    assert "黑盒子.install(" in src and "app.mainloop()" in src
