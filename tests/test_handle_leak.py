"""子程序綁在工具列身上的「系統代號」用完要還（2026-12-02，規格第 14 節原本列為已知未修）。
實測原因：tie_to_parent 拿到的代號只有工具列結束才會還——錄影每試一種編碼器、每錄完一支，打字校對模型每次閒置關掉，
都多留一個；設定失敗的時候也沒還。照舊寫法開關 20 次，工具列的系統代號就多 20 個。"""
import ctypes
import os
import subprocess
import sys
from ctypes import wintypes
from types import SimpleNamespace

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..'))
import process_win  # noqa: E402
import 打字監看  # noqa: E402
import 錄影  # noqa: E402

_k = ctypes.WinDLL("kernel32", use_last_error=True)
_k.GetCurrentProcess.restype = wintypes.HANDLE
_k.GetProcessHandleCount.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]


def handle_count():
    n = wintypes.DWORD()
    assert _k.GetProcessHandleCount(_k.GetCurrentProcess(), ctypes.byref(n))
    return n.value


def sleeper():
    return subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"],
                            creationflags=subprocess.CREATE_NO_WINDOW)


COUNT_IN_FRESH_PROCESS = r"""
import ctypes, subprocess, sys
from ctypes import wintypes
sys.path.insert(0, {here!r})
import process_win
k = ctypes.WinDLL("kernel32", use_last_error=True)
k.GetCurrentProcess.restype = wintypes.HANDLE
k.GetProcessHandleCount.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
def count():
    n = wintypes.DWORD(); assert k.GetProcessHandleCount(k.GetCurrentProcess(), ctypes.byref(n)); return n.value
def cycle(release):
    p = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"], creationflags=subprocess.CREATE_NO_WINDOW)
    job = process_win.tie_to_parent(p)
    assert job
    p.kill(); p.wait()
    if release:
        process_win.release_job(job)
cycle(True)
b = count(); [cycle(True) for _ in range(20)]; good = count() - b
b = count(); [cycle(False) for _ in range(20)]; bad = count() - b
print(good, bad)
"""


@pytest.mark.integration
def test_tie_and_release_does_not_grow_handles():
    """在乾淨的新程式裡量：跟其他測試同一個程式量時，別的測試留下的背景工作也會開代號（全部一起跑時差 8 個、
    單獨跑差 0 個），量不準。同時量「不還」的對照組，確定這個量法真的抓得到外漏"""
    code = COUNT_IN_FRESH_PROCESS.format(here=os.path.join(HERE, '..'))
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=120,
                         creationflags=subprocess.CREATE_NO_WINDOW)
    good, bad = map(int, out.stdout.split())
    assert good <= 2, f"用完就還，開關 20 次後系統代號還是多了 {good} 個"
    assert bad >= 18, f"對照組（不還）只多了 {bad} 個，量法抓不到外漏"


@pytest.mark.integration
def test_releasing_job_ends_child_like_before():
    """還代號＝子程序跟著結束（原本的設計），所以只能在子程序該結束時才還"""
    p = sleeper()
    job = process_win.tie_to_parent(p)
    process_win.release_job(job)
    assert p.wait(timeout=10) is not None


def test_failed_tie_gives_the_handle_back():
    """綁不上（例如程序代號無效）時，剛建的那個也要還，不能留著"""
    process_win.tie_to_parent(SimpleNamespace(_handle=0))
    before = handle_count()
    for _ in range(20):
        assert process_win.tie_to_parent(SimpleNamespace(_handle=0)) is None
    assert handle_count() - before <= 2


def test_release_nothing_is_fine():
    process_win.release_job(None)
    process_win.release_job(0)


class Proc:
    """假的 ffmpeg：exits=True 表示 1 秒內就結束（這種編碼器開不起來）"""
    def __init__(self, args, exits):
        self.args, self.exits, self.returncode = args, exits, (1 if exits else None)

    def wait(self, timeout=None):
        if self.exits:
            return 1
        raise subprocess.TimeoutExpired("ffmpeg", timeout)

    def poll(self):
        return self.returncode

    def communicate(self, data=None, timeout=None):
        self.returncode = 0
        return b"", b""

    def kill(self):
        self.returncode = -9


class Audio:
    format, started_at = None, None

    def start(self, path):
        pass

    def stop(self):
        pass


@pytest.fixture
def jobs(monkeypatch, tmp_path):
    made, released = [], []

    def tie(proc):
        made.append(len(made) + 1)
        return made[-1]
    monkeypatch.setattr(錄影.process_win, "tie_to_parent", tie)
    monkeypatch.setattr(錄影.process_win, "release_job", lambda job: job and released.append(job))  # 還 None 本來就不做事
    monkeypatch.setattr(錄影, "find_ffmpeg", lambda: "ffmpeg.exe")
    monkeypatch.setattr(錄影, "find_microphone", lambda ffmpeg, run: None)
    monkeypatch.setattr(錄影, "VIDEO_DIR", str(tmp_path / "Videos"))
    monkeypatch.setattr(錄影.tempfile, "gettempdir", lambda: str(tmp_path))
    monkeypatch.setattr(錄影, "log", lambda text: None)
    return made, released


def recorder(fail_first):
    tries = []

    def popen(args, **kw):
        tries.append(args)
        return Proc(args, exits=fail_first and len(tries) == 1)
    return 錄影.RegionRecorder(popen, audio_factory=Audio, run=lambda *a, **k: None)


def test_failed_encoder_attempt_gives_handle_back(jobs):
    made, released = jobs
    r = recorder(fail_first=True)
    r.start((0, 0, 800, 600))
    assert made == [1, 2] and released == [1]  # 顯示卡編碼器開不起來那次的代號馬上還，正在錄的留著
    r.stop()
    assert released == [1, 2]  # 錄完（不管有沒有存成功）就還


def test_all_attempts_fail_gives_every_handle_back(monkeypatch, jobs):
    made, released = jobs
    r = 錄影.RegionRecorder(lambda args, **kw: Proc(args, exits=True), audio_factory=Audio, run=lambda *a, **k: None)
    with pytest.raises(錄影.RecordError):
        r.start((0, 0, 800, 600))
    assert released == made and made


def test_next_recording_does_not_kill_or_leak(jobs):
    made, released = jobs
    r = recorder(fail_first=False)
    r.start((0, 0, 800, 600))
    r.stop()
    r.start((0, 0, 800, 600))
    assert released == [1] and r.is_recording()  # 第二支正在錄，它的代號不能被還（還了錄影就會被砍掉）


def test_typing_model_stop_gives_handle_back(monkeypatch):
    released = []
    monkeypatch.setattr(打字監看, "release_job", lambda job: job and released.append(job))  # 還 None 本來就不做事
    model = 打字監看.LocalModel()
    model.proc = SimpleNamespace(terminate=lambda: None)
    model.job = 42
    model.stop()
    model.stop()  # 閒置檢查和下一次啟動都會叫 stop：同一個代號只能還一次
    assert released == [42] and model.job is None and model.proc is None
