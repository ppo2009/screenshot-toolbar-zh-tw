"""踩坑 40：開機剛登入時工作區還沒好，工具列被擺到 (0,0)，看起來像不見了"""
import importlib.util
import os
import sys
from types import SimpleNamespace
from unittest.mock import Mock


HERE = os.path.dirname(__file__)
sys.path.insert(0, os.path.join(HERE, '..', 'lib'))
spec = importlib.util.spec_from_file_location("截圖_boot_position_40", os.path.join(HERE, '..', '工具列.py'))
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)


class FakeUser32:
    def __init__(self, work, screen=(3440, 1440)):
        self.work, self.screen = work, screen

    def SystemParametersInfoW(self, action, _, ref, __):
        rect = ref._obj
        rect.left, rect.top, rect.right, rect.bottom = self.work
        return 1

    def GetSystemMetrics(self, i):
        return self.screen[i]


def _toolbar(monkeypatch, tmp_path, work, pinned=None, pos=(0, 0)):
    monkeypatch.setattr(mod, "user32", FakeUser32(work))
    monkeypatch.setattr(mod, "log", lambda t: None)
    cfg = tmp_path / "pos.json"
    if pinned:
        cfg.write_text('{"pinned": true, "x": %d, "y": %d}' % pinned, encoding="utf-8")
    monkeypatch.setattr(mod, "TOOLBAR_POS_FILE", str(cfg))
    tb = object.__new__(mod.Toolbar)
    tb.busy = False
    tb.winfo_reqwidth, tb.winfo_reqheight = lambda: 217, lambda: 56
    tb.update_idletasks = lambda: None
    tb.cur = list(pos)
    tb.winfo_x, tb.winfo_y = (lambda: tb.cur[0]), (lambda: tb.cur[1])

    def geometry(s):
        _, x, y = s.split("+")
        tb.cur[:] = [int(x), int(y)]
    tb.geometry = geometry
    tb._pin_var, tb.grip = Mock(), Mock()
    return tb


def test_empty_work_area_does_not_place_at_corner(monkeypatch, tmp_path):
    tb = _toolbar(monkeypatch, tmp_path, work=(0, 0, 0, 0), pos=(500, 500))
    tb._position_on_primary_monitor()
    assert tb.cur == [500, 500]  # 修前：搬到 (0,0)
    assert tb._auto_pos == "等螢幕"


def test_settles_once_screen_is_ready(monkeypatch, tmp_path):
    tb = _toolbar(monkeypatch, tmp_path, work=(0, 0, 0, 0))
    tb._position_on_primary_monitor()
    mod.user32.work = (0, 0, 3440, 1386)
    tb._settle_position()
    assert tb.cur == [3440 - 217 - 40, 1386 - 56 - 24]


def test_wrong_early_spot_gets_corrected(monkeypatch, tmp_path):
    """開機時工作區是小的暫時解析度：先擺在那裡，螢幕好了再擺到右下角"""
    tb = _toolbar(monkeypatch, tmp_path, work=(0, 0, 1024, 768))
    tb._position_on_primary_monitor()
    assert tb.cur == [1024 - 257, 768 - 80]
    mod.user32.work = (0, 0, 3440, 1386)
    tb._settle_position()
    assert tb.cur == [3183, 1306]


def test_user_dragged_toolbar_is_left_alone(monkeypatch, tmp_path):
    tb = _toolbar(monkeypatch, tmp_path, work=(0, 0, 3440, 1386))
    tb._position_on_primary_monitor()
    tb._pinned = False
    tb._drag_start(SimpleNamespace(x_root=3200, y_root=1320))
    tb.cur[:] = [1000, 700]
    tb._settle_position()
    assert tb.cur == [1000, 700]


def test_moved_by_windows_is_not_fought(monkeypatch, tmp_path):
    """不是我們擺的位置了，就不再管（交給「搬回主螢幕」那條）"""
    tb = _toolbar(monkeypatch, tmp_path, work=(0, 0, 3440, 1386))
    tb._position_on_primary_monitor()
    tb.cur[:] = [100, 100]
    tb._settle_position()
    assert tb.cur == [100, 100] and tb._auto_pos is None


def test_pinned_position_waits_for_screen(monkeypatch, tmp_path):
    tb = _toolbar(monkeypatch, tmp_path, work=(0, 0, 3440, 1386), pinned=(2000, 1300), pos=(9, 9))
    mod.user32.screen = (0, 0)
    tb._position_on_primary_monitor()
    assert tb.cur == [9, 9]
    mod.user32.screen = (3440, 1440)
    tb._settle_position()
    assert tb.cur == [2000, 1300]


def test_unpinning_does_not_jump_to_corner(monkeypatch, tmp_path):
    """Argon 審查：釘選狀態開機，取消釘選後沒拖動，10 秒內不能被搬到右下角"""
    tb = _toolbar(monkeypatch, tmp_path, work=(0, 0, 3440, 1386), pinned=(500, 500))
    tb._position_on_primary_monitor()
    assert tb.cur == [500, 500]
    tb.flash, tb.btn = Mock(), Mock()
    mod.Toolbar._toggle_pin(tb)   # 取消釘選
    assert tb._pinned is False
    tb._settle_position()
    assert tb.cur == [500, 500]   # 修前：跳到 (3183, 1306)


def test_normal_tick_does_nothing(monkeypatch, tmp_path):
    tb = _toolbar(monkeypatch, tmp_path, work=(0, 0, 3440, 1386))
    tb._position_on_primary_monitor()
    tb.geometry = Mock()
    tb._settle_position()
    tb.geometry.assert_not_called()
