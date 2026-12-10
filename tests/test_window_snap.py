"""框選時自動框住滑鼠下的視窗（董事長 2026-11-24，學 Snipaste／Snow Shot 類工具；規格第 2 節第 9 條）：
滑鼠移到哪個視窗就先亮出那個視窗的範圍，點一下（不拖）就截它；拖曳照舊自己框；點在桌面上照舊等於取消。
隱藏的系統視窗（輸入法那層整個螢幕大的）、桌面本身、穿透滑鼠的視窗、自己的視窗都不能算。"""
import os
import sys
from types import SimpleNamespace
from unittest.mock import Mock

from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..'))
import 選取畫面  # noqa: E402
import 螢幕視窗  # noqa: E402

OWN = 111
#           類別, 矩形, 看得見, 被隱藏, 穿透, pid（由上而下）
WINDOWS = [("TkTopLevel", (2537, 1384, 2728, 1431), True, False, False, OWN),          # 自己的工具列
           ("Shell_TrayWnd", (0, 1398, 3440, 1440), True, False, False, 2),           # 工作列
           ("Windows.UI.Core.CoreWindow", (0, 0, 3440, 1440), True, True, False, 3),  # 輸入法那層（被隱藏）
           ("Overlay", (0, 0, 3440, 1440), True, False, True, 4),                     # 穿透滑鼠的覆蓋層
           ("Chrome_WidgetWin_1", (100, 100, 900, 700), True, False, False, 5),       # 瀏覽器
           ("Tiny", (10, 10, 30, 30), True, False, False, 6),                         # 太小
           ("Hidden", (0, 0, 500, 500), False, False, False, 7),                      # 沒顯示
           ("Chrome_WidgetWin_1", (0, 0, 3440, 1398), True, False, False, 8),         # 最大化的視窗
           ("Progman", (-1920, 0, 3440, 1440), True, False, False, 9)]                # 桌面本身


def test_pick_keeps_real_windows_in_z_order():
    assert 螢幕視窗.pick_snap_windows(WINDOWS, OWN) == [(0, 1398, 3440, 1440), (100, 100, 900, 700), (0, 0, 3440, 1398)]


def test_window_at_takes_the_topmost():
    rects = 螢幕視窗.pick_snap_windows(WINDOWS, OWN)
    assert 螢幕視窗.window_at(rects, 500, 400) == (100, 100, 900, 700)   # 瀏覽器在最大化視窗上面
    assert 螢幕視窗.window_at(rects, 2000, 400) == (0, 0, 3440, 1398)
    assert 螢幕視窗.window_at(rects, 500, 1420) == (0, 1398, 3440, 1440)
    assert 螢幕視窗.window_at(rects, -500, 400) is None                   # 左邊螢幕只有桌面


def test_snap_box_is_clipped_to_screen_in_canvas_coords():
    def sel(rects, vx=-100):
        return SimpleNamespace(snap_rects=rects, vx=vx, vy=0, full=Image.new("RGB", (1000, 800)))
    rects = [(-50, 18, 400, 3000)]  # LINE 視窗實測會超出螢幕下緣
    assert 選取畫面.window_box_under(sel(rects), 100, 50) == (50, 18, 500, 800)  # 畫布 100 ＝ 桌面 0
    assert 選取畫面.window_box_under(sel(rects), 900, 50) is None
    assert 選取畫面.window_box_under(sel([(0, 0, 5, 5)], vx=0), 1, 1) is None  # 夾完太小不算
    assert 選取畫面.window_box_under(sel([]), 100, 50) is None  # 沒記到視窗（查失敗）
    assert 選取畫面.window_box_under(SimpleNamespace(), 100, 50) is None  # 舊的假框選畫面沒有這個欄位


def test_listing_failure_means_no_snapping(monkeypatch):
    logs = []
    monkeypatch.setattr(螢幕視窗, "_list_snap_windows", Mock(side_effect=OSError("壞了")))
    monkeypatch.setattr(螢幕視窗, "log", logs.append)
    assert 螢幕視窗.snap_windows() == []
    assert logs and "壞了" in logs[0]


def selector(confirm=True, rects=((100, 100, 900, 700),)):
    sel = SimpleNamespace(full=Image.new("RGB", (1000, 800), "white"), vx=0, vy=0, start=None, mode="select",
                          confirm=confirm, snap_rects=list(rects), hover_box=None, sel_box=None, _drag_kind=None,
                          crop_id=None, rect_id=None, size_id=None, hint=1, master=SimpleNamespace(),
                          canvas=SimpleNamespace(delete=Mock(), configure=Mock()),
                          _draw_selection=Mock(), _enter_adjust=Mock(), finish=Mock())
    sel.box = lambda e: 選取畫面.Selector.box(sel, e)
    sel._clear_hover = lambda: 選取畫面.Selector._clear_hover(sel)
    return sel


def test_hover_shows_window_and_redraws_only_on_change():
    sel = selector()
    選取畫面.Selector._update_cursor(sel, SimpleNamespace(x=500, y=400))
    選取畫面.Selector._update_cursor(sel, SimpleNamespace(x=510, y=410))
    sel._draw_selection.assert_called_once_with(100, 100, 900, 700)
    assert sel.hover_box == (100, 100, 900, 700)


def test_hover_off_window_clears_preview():
    sel = selector()
    選取畫面.Selector._update_cursor(sel, SimpleNamespace(x=500, y=400))
    sel.crop_id, sel.rect_id, sel.size_id = 7, 8, 9
    選取畫面.Selector._update_cursor(sel, SimpleNamespace(x=950, y=750))
    assert sel.hover_box is None and sel.crop_id is sel.rect_id is sel.size_id is None
    assert sel.canvas.delete.call_count == 3


def test_no_hover_while_dragging_or_adjusting():
    sel = selector()
    sel.start = (10, 10)
    選取畫面.Selector._update_cursor(sel, SimpleNamespace(x=500, y=400))
    sel.start, sel.mode, sel.sel_box = None, "adjust", (0, 0, 50, 50)
    選取畫面.Selector._update_cursor(sel, SimpleNamespace(x=500, y=400))
    sel._draw_selection.assert_not_called()


def test_click_on_window_selects_it_in_line_mode():
    sel = selector(confirm=True)
    選取畫面.Selector.press(sel, SimpleNamespace(x=500, y=400))
    選取畫面.Selector.release(sel, SimpleNamespace(x=502, y=401))
    sel._enter_adjust.assert_called_once_with((100, 100, 900, 700))
    sel.finish.assert_not_called()
    assert sel.region == (100, 100, 900, 700)


def test_click_on_window_finishes_for_other_buttons():
    sel = selector(confirm=False)
    sel.vx, sel.vy = -1920, 0  # 左邊還有一台螢幕：視窗座標要換成畫布座標
    sel.snap_rects = [(-1820, 100, -1020, 700)]
    選取畫面.Selector.press(sel, SimpleNamespace(x=500, y=400))
    選取畫面.Selector.release(sel, SimpleNamespace(x=500, y=400))
    assert sel.finish.call_args.args[0].size == (800, 600)
    assert sel.region == (-1820, 100, -1020, 700)  # 錄影、釘圖用虛擬桌面座標


def test_click_on_desktop_is_still_cancel():
    sel = selector()
    選取畫面.Selector.press(sel, SimpleNamespace(x=950, y=750))
    選取畫面.Selector.release(sel, SimpleNamespace(x=950, y=750))
    sel.finish.assert_called_once_with(None)


def test_drag_still_uses_own_box():
    sel = selector(confirm=False)
    選取畫面.Selector.press(sel, SimpleNamespace(x=200, y=200))
    選取畫面.Selector.release(sel, SimpleNamespace(x=400, y=350))
    assert sel.finish.call_args.args[0].size == (200, 150)


def test_hint_mentions_click_to_capture_window():
    src = open(os.path.join(HERE, '..', '選取畫面.py'), encoding="utf-8").read()
    assert "點一下截滑鼠下的視窗" in src
