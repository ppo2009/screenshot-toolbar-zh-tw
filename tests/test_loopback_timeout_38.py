"""踩坑 38：錄電腦聲音啟動逾時後，背景不能繼續錄（暫存檔會一直長、刪不掉）"""
import os
import sys
import time

import pytest

sys.path[:0] = [os.path.join(os.path.dirname(__file__), '..'), os.path.join(os.path.dirname(__file__), '..', 'lib')]
import loopback_audio as la  # noqa: E402


@pytest.mark.slow
def test_thread_stops_after_start_timeout(monkeypatch, tmp_path):
    real = la.comtypes.CoCreateInstance

    def slow(*a, **k):  # 裝置開很慢（藍牙耳機重連、剛從睡眠醒來）
        time.sleep(1.0)
        return real(*a, **k)
    monkeypatch.setattr(la.comtypes, "CoCreateInstance", slow)
    r = la.LoopbackRecorder()
    path = tmp_path / "a.raw"
    with pytest.raises(RuntimeError, match="逾時"):
        r.start(str(path), timeout=0.2)
    r._thread.join(10)
    assert not r._thread.is_alive()          # 修前：一直活著、一直寫
    assert not path.exists() or path.stat().st_size == 0
    if path.exists():
        os.remove(path)                       # 檔案沒被佔住，刪得掉
