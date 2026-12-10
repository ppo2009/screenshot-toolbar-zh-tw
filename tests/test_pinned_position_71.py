"""固定位置的工具列被 Windows 搬走，要擺回去（2026-11-16 踩坑 71：開機後被搬到左上角 (0,0)，
舊程式把「位置跟自己擺的不一樣」當成人拖過，就不擺回，看起來像不見了；規格第 1 節第 4 條）"""
import importlib.util
import os
import sys
from types import SimpleNamespace

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..'))
spec = importlib.util.spec_from_file_location("截圖_pinned_71", os.path.join(HERE, '..', '工具列.py'))
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)

PIN = (2537, 1384)


def _toolbar(monkeypatch, now, pinned=True, busy=False, auto=PIN, target=PIN):
    logs, moves = [], []
    monkeypatch.setattr(mod, "log", logs.append)
    tb = SimpleNamespace(_pinned=pinned, _auto_pos=auto, busy=busy, pos=list(now))
    tb.update_idletasks = lambda: None
    tb.winfo_x = lambda: tb.pos[0]
    tb.winfo_y = lambda: tb.pos[1]
    tb._default_position = lambda: target

    def geometry(text):
        moves.append(text)
        x, y = text.lstrip("+").split("+")
        tb.pos = [int(x), int(y)]
    tb.geometry = geometry
    tb._return_to_pin = lambda: mod.Toolbar._return_to_pin(tb)
    return tb, logs, moves


def test_pinned_toolbar_moved_by_windows_comes_back(monkeypatch):
    tb, logs, moves = _toolbar(monkeypatch, now=(0, 0))
    mod.Toolbar._settle_position(tb)
    assert moves == ["+2537+1384"] and tuple(tb.pos) == PIN
    assert len(logs) == 1 and "(0, 0)" in logs[0] and "釘選" in logs[0]


def test_pinned_toolbar_moved_by_windows_comes_back_even_after_auto_was_cleared(monkeypatch):
    """舊程式第一次看到位置不對就清掉 _auto_pos；之後就算再查也不擺回。釘選時不能靠 _auto_pos"""
    tb, logs, moves = _toolbar(monkeypatch, now=(0, 0), auto=None)
    mod.Toolbar._settle_position(tb)
    assert moves == ["+2537+1384"]


def test_pinned_toolbar_already_in_place_is_left_alone(monkeypatch):
    tb, logs, moves = _toolbar(monkeypatch, now=PIN)
    mod.Toolbar._settle_position(tb)
    assert moves == [] and logs == []


def test_pinned_toolbar_waits_while_busy(monkeypatch):
    tb, logs, moves = _toolbar(monkeypatch, now=(0, 0), busy=True)
    mod.Toolbar._settle_position(tb)
    assert moves == [] and logs == []  # 截圖、錄影進行中不動它（截圖時工具列會先藏起來）


def test_pinned_toolbar_waits_for_screen(monkeypatch):
    tb, logs, moves = _toolbar(monkeypatch, now=(0, 0), target=None)
    mod.Toolbar._settle_position(tb)
    assert moves == [] and logs == []


def test_pinned_position_off_the_current_screen_is_clamped(monkeypatch):
    """關螢幕時只剩 1920×1080：_default_position 會夾在主螢幕內，就擺到夾過的位置"""
    tb, logs, moves = _toolbar(monkeypatch, now=(0, 0), target=(1703, 1024))
    mod.Toolbar._settle_position(tb)
    assert moves == ["+1703+1024"]


def test_same_wrong_spot_is_logged_once(monkeypatch):
    """Windows 不讓搬（位置一直沒變）時，每 10 秒試一次，但同一個錯位置只記一行"""
    tb, logs, moves = _toolbar(monkeypatch, now=(0, 0))
    tb.geometry = lambda text: moves.append(text)  # 搬不動
    for _ in range(3):
        mod.Toolbar._settle_position(tb)
    assert len(moves) == 3 and len(logs) == 1


def test_unpinned_toolbar_dragged_by_person_stays(monkeypatch):
    """沒固定時照舊：位置跟工具自己擺的不一樣＝人拖過，不幫他搬"""
    tb, logs, moves = _toolbar(monkeypatch, now=(500, 500), pinned=False)
    mod.Toolbar._settle_position(tb)
    assert moves == [] and tb._auto_pos is None


def test_errors_do_not_escape(monkeypatch):
    seen = []
    monkeypatch.setattr(mod, "log_once", lambda tb, where, ex: seen.append(where))
    tb, logs, moves = _toolbar(monkeypatch, now=(0, 0))

    def broken():
        raise RuntimeError("視窗已關")
    tb._default_position = broken
    mod.Toolbar._settle_position(tb)
    assert seen and moves == []
