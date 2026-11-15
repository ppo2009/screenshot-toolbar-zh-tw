"""排程去開工具列時，舊的還在收尾就等它，不直接放棄（2026-11-06 22:36 排程開了卻沒開成）"""
import importlib.util
import os
import subprocess
import sys
import uuid
from types import SimpleNamespace
from unittest.mock import Mock
import pytest

HERE = os.path.join(os.path.dirname(__file__), '..')
sys.path.insert(0, os.path.join(HERE, 'lib'))
spec = importlib.util.spec_from_file_location("截圖_single_wait", os.path.join(HERE, '工具列.py'))
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)


class Clock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t

    def sleep(self, s):
        self.t += s


def test_free_lock_starts_right_away():
    c = Clock()
    assert mod.claim_single_instance(mutex_exists=lambda: False, window_alive=lambda: False, sleep=c.sleep, clock=c) == ("ok", 0.0)


def test_real_toolbar_running_exits_without_waiting():
    c = Clock()
    result, waited = mod.claim_single_instance(mutex_exists=lambda: True, window_alive=lambda: True, sleep=c.sleep, clock=c)
    assert result == "running" and waited == 0.0


def test_old_one_still_closing_is_waited_for():
    c = Clock()
    states = iter([True, True, True, False])
    result, waited = mod.claim_single_instance(mutex_exists=lambda: next(states), window_alive=lambda: False,
                                               sleep=c.sleep, clock=c)
    assert result == "ok" and waited == 3.0


def test_old_one_stuck_gives_up_after_timeout():
    c = Clock()
    result, waited = mod.claim_single_instance(mutex_exists=lambda: True, window_alive=lambda: False, timeout=10,
                                               sleep=c.sleep, clock=c)
    assert result == "timeout" and waited > 10


@pytest.mark.integration
def test_probe_does_not_keep_someone_elses_lock_alive():
    """查鎖的時候拿到的代號要關掉，否則舊的結束了，鎖還是因為我們而存在，永遠開不起來"""
    name = f"測試鎖_{uuid.uuid4().hex}"
    code = ("import ctypes,time;k=ctypes.WinDLL('kernel32');"
            "k.CreateMutexW.argtypes=[ctypes.c_void_p,ctypes.c_int,ctypes.c_wchar_p];k.CreateMutexW.restype=ctypes.c_void_p;"
            f"k.CreateMutexW(None,False,{name!r});print('ok',flush=True);time.sleep(30)")
    holder = subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE, text=True,
                              creationflags=subprocess.CREATE_NO_WINDOW)
    assert holder.stdout.readline().strip() == "ok"
    assert mod._mutex_probe(name) is True
    holder.kill()
    holder.wait()
    assert mod._mutex_probe(name) is False  # 舊的走了，這次拿得到，而且留著當自己的鎖
    assert mod._mutex_probe(name) is True


def test_window_check_reads_visible_toolbar():
    assert mod.toolbar_window_alive(find=lambda: 0) is False


def test_exit_asks_first(monkeypatch):
    tb = SimpleNamespace(destroy=Mock())
    monkeypatch.setattr(mod.messagebox, "askyesno", lambda *a, **k: False)
    mod.Toolbar._confirm_exit(tb)
    tb.destroy.assert_not_called()
    logs = []
    monkeypatch.setattr(mod.messagebox, "askyesno", lambda *a, **k: True)
    monkeypatch.setattr(mod, "log", logs.append)
    mod.Toolbar._confirm_exit(tb)
    tb.destroy.assert_called_once_with()
    assert "結束" in logs[0]


def test_menu_exit_uses_confirmation():
    src = open(os.path.join(HERE, "工具列.py"), encoding="utf-8").read()
    assert 'self.menu.add_command(label="結束", command=self._confirm_exit)' in src
    assert 'label="結束", command=self.destroy' not in src
