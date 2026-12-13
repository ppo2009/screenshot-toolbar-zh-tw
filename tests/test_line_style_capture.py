"""✂ 截圖改成 LINE 那樣：框完先調整範圍，下面一排工具再選動作（董事長 2026-11-04）"""
import importlib.util
import os
import sys
import tkinter as tk
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from PIL import Image
import 圖片標注  # noqa: E402  拆檔後名字在這個檔（2026-11-14）
import 框選幾何  # noqa: E402  拆檔後名字在這個檔（2026-11-14）

HERE = os.path.join(os.path.dirname(__file__), '..')
sys.path[:0] = [HERE, os.path.join(HERE, 'lib')]
spec = importlib.util.spec_from_file_location("截圖_line", os.path.join(HERE, '工具列.py'))
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)
BOX = (100, 100, 400, 300)


@pytest.mark.parametrize("x,y,want", [
    (100, 100, "nw"), (250, 100, "n"), (400, 100, "ne"), (100, 200, "w"), (400, 200, "e"),
    (100, 300, "sw"), (250, 300, "s"), (400, 300, "se"), (250, 200, "move"), (500, 500, None), (50, 200, None)])
def test_hit_test(x, y, want):
    assert 框選幾何.hit_test(BOX, x, y) == want


def test_resize_keeps_inside_screen_and_never_flips():
    assert 框選幾何.resize_box(BOX, "se", 5000, 5000, 1000, 800) == (100, 100, 1000, 800)
    assert 框選幾何.resize_box(BOX, "nw", -50, -50, 1000, 800) == (0, 0, 400, 300)
    x0, y0, x1, y1 = 框選幾何.resize_box(BOX, "e", 0, 200, 1000, 800)   # 拖過對邊
    assert x1 - x0 == 框選幾何.MIN_BOX
    assert 框選幾何.resize_box(BOX, "n", 999, 150, 1000, 800) == (100, 150, 400, 300)  # 只動上邊


def test_bar_goes_below_then_inside_and_stays_on_monitor():
    bounds = (0, 0, 1000, 800)
    assert 框選幾何.bar_position(BOX, 200, 40, bounds) == (100, 308)
    assert 框選幾何.bar_position((100, 100, 400, 790), 200, 40, bounds) == (100, 742)   # 下方放不下
    assert 框選幾何.bar_position((900, 100, 990, 300), 300, 40, bounds)[0] == 700       # 右邊超出就左移


def test_bar_stays_on_second_monitor():
    second = (-1920, 213, 0, 1293)
    x, y = 框選幾何.bar_position((-300, 300, -100, 500), 600, 50, second)
    assert x + 600 <= 0 and y == 508


def selector(confirm=True):
    master = SimpleNamespace(trans_btn="翻譯鈕", explain_btn="白話鈕")
    sel = SimpleNamespace(full=Image.new("RGB", (1000, 800), "white"), start=(100, 100), vx=-10, vy=-20, master=master,
                          confirm=confirm, mode="select", sel_box=None, finish=Mock(), _enter_adjust=Mock(), _drag_kind=None)
    sel.box = lambda e: mod.Selector.box(sel, e)
    return sel


def test_plain_capture_stops_for_adjust_not_finish():
    sel = selector(confirm=True)
    mod.Selector.release(sel, SimpleNamespace(x=400, y=300))
    sel._enter_adjust.assert_called_once_with((100, 100, 400, 300))
    sel.finish.assert_not_called()


def test_other_buttons_still_finish_immediately():
    sel = selector(confirm=False)
    mod.Selector.release(sel, SimpleNamespace(x=400, y=300))
    sel.finish.assert_called_once()
    sel._enter_adjust.assert_not_called()


def test_tiny_click_is_cancel_even_in_line_mode():
    sel = selector(confirm=True)
    mod.Selector.release(sel, SimpleNamespace(x=103, y=103))
    sel.finish.assert_called_once_with(None)


@pytest.mark.parametrize("kind,attr,value", [
    ("edit", "edit_next", True), ("ocr", "ocr_next", True), ("trans", "ai_next", "翻譯"),
    ("explain", "ai_next", "白話解釋"), ("rec", "rec_next", True), ("copy", "copy_only_next", True)])
def test_actions_choose_existing_flows(kind, attr, value):
    sel = selector()
    sel.sel_box = BOX
    mod.Selector.act(sel, kind)
    assert getattr(sel.master, attr) == value
    assert sel.finish.call_args.args[0].size == (300, 200)
    assert sel.region == (90, 80, 390, 280)  # 錄影要用虛擬桌面座標


def test_translate_shows_progress_on_translate_button():
    sel = selector()
    sel.sel_box = BOX
    mod.Selector.act(sel, "trans")
    assert sel.master.ai_btn == "翻譯鈕"


def test_cancel_and_done():
    sel = selector()
    sel.sel_box = BOX
    mod.Selector.act(sel, "cancel")
    sel.finish.assert_called_once_with(None)
    sel = selector()
    sel.sel_box = BOX
    mod.Selector.act(sel, "done")
    assert sel.finish.call_args.args[0].size == (300, 200)
    assert not hasattr(sel.master, "ocr_next")


def test_enter_means_done_when_adjusting():
    sel = selector()
    sel.mode, sel.sel_box, sel.act = "adjust", BOX, Mock()
    mod.Selector.take_cover(sel)
    sel.act.assert_called_once_with("done")


def test_copy_only_copies_without_saving():
    tb = SimpleNamespace(attributes=Mock(), ocr_next=False, ai_next=None, edit_next=False, ai_btn=None, rec_next=False,
                         copy_only_next=True, busy=True, _selector=None, _store_capture=Mock(), _finish_capture=Mock())
    img = Image.new("RGB", (20, 20))
    mod.Toolbar.done(tb, img)
    tb._store_capture.assert_called_once_with(img, False)
    tb._finish_capture.assert_not_called()
    assert tb.busy is False and tb.copy_only_next is False


@pytest.mark.parametrize("kw,want", [({}, True), ({"ocr": True}, False), ({"edit": True}, False), ({"rec": True}, False)])
def test_only_plain_capture_asks_for_adjust(kw, want):
    tb = SimpleNamespace(busy=False, hide_on_capture=SimpleNamespace(get=lambda: False), _open_selector=Mock())
    mod.Toolbar.capture(tb, **kw)
    assert tb.confirm_next is want


@pytest.fixture
def status_toolbar():
    """真的 Tk 按鈕，測藏起來的按鈕什麼時候出現"""
    root = tk.Tk()
    root.withdraw()
    labels = {n: tk.Label(root, text=f"平常_{n}") for n in mod.STATUS_BUTTONS}
    for i, label in enumerate(labels.values()):
        label.grid(row=i, column=0)
        label.grid_remove()
    tb = SimpleNamespace(_flashing={}, _status_defaults={n: f"平常_{n}" for n in labels},
                         update_idletasks=Mock(), _ensure_on_primary=Mock(), **labels)
    yield tb
    root.destroy()


def test_recording_button_appears_with_timer_and_hides_after(status_toolbar):
    """工具列只剩剪刀時，錄影一定要看得到秒數和停止鈕，否則停不下來"""
    tb = status_toolbar
    mod.Toolbar._sync_status_buttons(tb)
    assert not tb.rec_btn.grid_info()
    tb.rec_btn.configure(text="⏹ 00:12")
    mod.Toolbar._sync_status_buttons(tb)
    assert tb.rec_btn.grid_info() and not tb.trans_btn.grid_info()
    tb._ensure_on_primary.assert_called_once_with()  # 變高不能超出螢幕
    tb.rec_btn.configure(text="平常_rec_btn")
    mod.Toolbar._sync_status_buttons(tb)
    assert not tb.rec_btn.grid_info()


def test_progress_and_flash_are_visible(status_toolbar):
    tb = status_toolbar
    tb.explain_btn.configure(text="⏳ AI 處理中…")
    tb._flashing[tb.trans_btn] = (1, "平常_trans_btn")
    mod.Toolbar._sync_status_buttons(tb)
    assert tb.explain_btn.grid_info() and tb.trans_btn.grid_info() and not tb.rec_btn.grid_info()


def test_no_change_does_not_move_toolbar(status_toolbar):
    tb = status_toolbar
    mod.Toolbar._sync_status_buttons(tb)
    tb._ensure_on_primary.assert_not_called()


def test_real_widgets_build_and_click(monkeypatch):
    """真的建出框線和工具排（視窗不顯示），按完成要走 finish"""
    monkeypatch.setattr(mod.選取畫面, "monitor_info_at", lambda x, y: SimpleNamespace(  # 工具排位置在 選取畫面.py 算
        rcMonitor=SimpleNamespace(left=0, top=0, right=1000, bottom=800)))
    root = tk.Tk()
    root.withdraw()
    try:
        win = tk.Toplevel(root)
        win.withdraw()
        canvas = tk.Canvas(win, width=1000, height=800)
        finish = Mock()
        sel = SimpleNamespace(canvas=canvas, full=Image.new("RGB", (1000, 800), "white"), vx=0, vy=0, master=SimpleNamespace(),
                              crop_id=None, rect_id=None, size_id=None, crop_img=None, handle_ids=[], bar=None, bar_id=None,
                              mode="select", sel_box=None, start=None, finish=finish)
        for name in ("_draw_selection", "_draw_handles", "_hide_bar", "_show_bar", "_leave_adjust", "act", "_enter_adjust"):
            setattr(sel, name, lambda *a, n=name: getattr(mod.Selector, n)(sel, *a))
        sel._enter_adjust(BOX)
        assert sel.mode == "adjust" and len(sel.handle_ids) == 8
        labels = sel.bar.winfo_children()
        assert [w.cget("text") for w in labels] == [t for t, _ in mod.選取畫面.SELECT_ACTIONS]
        sel._leave_adjust()
        assert sel.mode == "select" and sel.bar is None and sel.handle_ids == []
        sel._enter_adjust(BOX)
        sel.act("done")
        assert finish.call_args.args[0].size == (300, 200)
    finally:
        root.destroy()


def test_editor_opens_with_box_tool():
    # 工具排的按鈕在 選取畫面.py（拆檔第 4 批），編輯視窗在 工具列.py：兩個一起看
    src = "".join(open(os.path.join(HERE, f), encoding="utf-8").read() for f in ("工具列.py", "選取畫面.py", "編輯畫面.py"))
    assert '("□ 方框", "edit")' in src and '"✏ 畫筆", "edit"' not in src
    assert 'self.set_tool("rect")' in src and 'self.tool, self.color, self.width = "rect"' in src
    assert ("pen", "✏ 畫筆") in mod.Editor.TOOLS  # 編輯視窗裡還是可以改用畫筆


def test_mark_box_stays_inside_and_any_direction():
    assert 框選幾何.mark_box(BOX, (150, 150), (250, 220)) == (150, 150, 250, 220)
    assert 框選幾何.mark_box(BOX, (250, 220), (150, 150)) == (150, 150, 250, 220)
    assert 框選幾何.mark_box(BOX, (150, 150), (9999, 9999)) == (150, 150, 400, 300)


def marking_selector():
    sel = selector()
    sel.mode, sel.sel_box, sel._drag_kind, sel._drag_from = "adjust", BOX, "move", (150, 150)
    sel.finish_with_mark, sel._draw_mark, sel._show_bar = Mock(), Mock(), Mock()
    return sel


def test_drawing_red_box_finishes_on_release_without_pressing_done():
    sel = marking_selector()
    mod.Selector.release(sel, SimpleNamespace(x=250, y=220))
    sel.finish_with_mark.assert_called_once_with((150, 150, 250, 220))
    sel.finish.assert_not_called()


def test_tiny_click_inside_does_not_finish():
    sel = marking_selector()
    mod.Selector.release(sel, SimpleNamespace(x=153, y=153))
    sel.finish_with_mark.assert_not_called()
    sel._show_bar.assert_called_once_with()


def test_final_picture_is_big_area_with_red_box():
    sel = selector()
    sel.sel_box = BOX
    mod.Selector.finish_with_mark(sel, (150, 150, 250, 220))
    img = sel.finish.call_args.args[0]
    assert img.size == (300, 200)                       # 整個大範圍
    assert img.getpixel((50, 80)) == (255, 59, 48)      # 紅框左邊（換算成圖內座標）
    assert img.getpixel((100, 85)) == (255, 255, 255)   # 紅框裡面還是原圖
    assert sel.region == (90, 80, 390, 280)


def test_mosaic_opens_editor_with_mosaic_tool(monkeypatch):
    sel = selector()
    sel.sel_box = BOX
    mod.Selector.act(sel, "mosaic")
    assert sel.master.edit_next is True and sel.master.edit_tool_next == "mosaic"
    editor = Mock()
    monkeypatch.setattr(mod, "Editor", Mock(return_value=editor))
    tb = SimpleNamespace(attributes=Mock(), ocr_next=False, ai_next=None, edit_next=True, edit_tool_next="mosaic", ai_btn=None,
                         rec_next=False, copy_only_next=False, busy=True, _selector=None, _finish_capture=Mock())
    mod.Toolbar.done(tb, Image.new("RGB", (20, 20)))
    editor.set_tool.assert_called_once_with("mosaic")
    assert tb.edit_tool_next is None  # 下一次不會殘留


def test_plain_edit_keeps_default_box_tool(monkeypatch):
    editor = Mock()
    monkeypatch.setattr(mod, "Editor", Mock(return_value=editor))
    tb = SimpleNamespace(attributes=Mock(), ocr_next=False, ai_next=None, edit_next=True, ai_btn=None, rec_next=False,
                         copy_only_next=False, busy=True, _selector=None, _finish_capture=Mock())
    mod.Toolbar.done(tb, Image.new("RGB", (20, 20)))
    editor.set_tool.assert_not_called()


def test_bar_has_mosaic_instead_of_cancel():
    kinds = [k for _, k in mod.選取畫面.SELECT_ACTIONS]
    assert "mosaic" in kinds and "cancel" not in kinds
    assert ("mosaic", "▦ 馬賽克") in mod.Editor.TOOLS


def stripes():
    img = Image.new("RGB", (240, 240), "white")
    for i in range(0, 240, 4):
        for y in range(240):
            img.putpixel((i, y), (0, 0, 0))
            img.putpixel((i + 1, y), (0, 0, 0))
    return img


def test_mosaic_pen_only_changes_where_painted():
    base = stripes()
    out = 圖片標注.render_ops(base, [{"kind": "mosaic_pen", "points": [(30, 120), (200, 120)], "width": 3}])
    row_in = {out.getpixel((x, 120)) for x in range(40, 190)}
    assert len(row_in) < len({base.getpixel((x, 120)) for x in range(40, 190)}) or row_in != {(0, 0, 0), (255, 255, 255)}
    assert all(out.getpixel((x, 5)) == base.getpixel((x, 5)) for x in range(240))     # 沒塗到的地方不變
    assert all(out.getpixel((x, 235)) == base.getpixel((x, 235)) for x in range(240))
    assert base.getpixel((40, 120)) in ((0, 0, 0), (255, 255, 255))                    # 原圖沒被改


def test_mosaic_pen_click_works_and_edge_is_safe():
    base = stripes()
    out = 圖片標注.render_ops(base, [{"kind": "mosaic_pen", "points": [(120, 120)], "width": 6}])
    assert out.tobytes() != base.tobytes()
    圖片標注.render_ops(base, [{"kind": "mosaic_pen", "points": [(-500, -500), (9999, 9999)], "width": 12}])  # 超出畫面不能出錯
    圖片標注.render_ops(base, [{"kind": "mosaic_pen", "points": [(-500, -500)], "width": 3}])


def test_ai_box_mosaic_still_works():
    base = stripes()
    out = 圖片標注.render_ops(base, [{"kind": "mosaic", "box": (50, 50, 150, 150)}])
    assert out.tobytes() != base.tobytes()


def test_tool_makes_brush_strokes_not_boxes():
    ed = SimpleNamespace(tool="mosaic", cur={"kind": "mosaic", "start": (10, 10), "points": [(10, 10), (40, 40)],
                                             "color": "#FF3B30", "width": 6}, temp=None, ops=[], redraw=Mock(),
                         canvas=Mock(), to_img=lambda e: (40, 40), _remember=Mock())
    mod.Editor.release(ed, None)
    assert ed.ops[0]["kind"] == "mosaic_pen" and ed.ops[0]["points"] == [(10, 10), (40, 40)]
    ed.redraw.assert_called_once_with()


def test_brush_stroke_can_be_selected_moved():
    ed = SimpleNamespace(ops=[{"kind": "mosaic_pen", "points": [(10, 10), (40, 40)], "width": 3}])
    mod.Editor._shift_op(ed, 0, 5, 7)
    assert ed.ops[0]["points"] == [(15, 17), (45, 47)]
    assert mod.Editor._op_bbox(ed, ed.ops[0]) is not None


def test_ocr_result_is_shown_and_copied(monkeypatch):
    window, copied = Mock(), []
    monkeypatch.setattr(mod, "TextWindow", window)
    monkeypatch.setattr(mod.clipboard_win, "set_text", lambda t: copied.append(t) or True)
    tb = SimpleNamespace()
    mod.Toolbar._show_ocr_text(tb, "  辨識到的字  ")
    window.assert_called_once_with(tb, "辨識到的字", copied=True)
    assert copied == ["辨識到的字"]


def test_ocr_list_style_text_is_copied(monkeypatch):
    """公文條列「（一）…」開頭是正常內容，不能被當成辨識失敗"""
    window, copied = Mock(), []
    monkeypatch.setattr(mod, "TextWindow", window)
    monkeypatch.setattr(mod.clipboard_win, "set_text", lambda t: copied.append(t) or True)
    mod.Toolbar._show_ocr_text(SimpleNamespace(), "（一）本專案生效")
    assert copied == ["（一）本專案生效"]


@pytest.mark.parametrize("text", ["", "   "])
def test_ocr_nothing_found_keeps_clipboard(monkeypatch, text):
    window = Mock()
    monkeypatch.setattr(mod, "TextWindow", window)
    monkeypatch.setattr(mod.clipboard_win, "set_text", lambda t: pytest.fail("不該動剪貼簿"))
    tb = SimpleNamespace()
    mod.Toolbar._show_ocr_text(tb, text)
    window.assert_called_once_with(tb, "（沒有辨識到文字）", copied=False)


def test_ocr_failure_logged_shown_and_keeps_clipboard(monkeypatch):
    window, logs = Mock(), []
    monkeypatch.setattr(mod, "TextWindow", window)
    monkeypatch.setattr(mod, "log", logs.append)
    monkeypatch.setattr(mod.clipboard_win, "set_text", lambda t: pytest.fail("不該動剪貼簿"))
    mod.Toolbar._show_ocr_text(SimpleNamespace(), mod.OCR_FAIL_PREFIX + "壞了）")
    assert window.called and "文字辨識失敗" in logs[0]


def test_toolbar_text_button_uses_window_and_menu_path_does_not(monkeypatch):
    monkeypatch.setattr(mod, "run_ocr_async", lambda w, img, cb: cb("字"))
    img = Image.new("RGB", (20, 20))
    base = dict(attributes=Mock(), ocr_next=True, ai_next=None, edit_next=False, ai_btn=None, rec_next=False, copy_only_next=False,
                busy=True, _selector=None)
    tb = SimpleNamespace(ocr_show_next=True, _show_ocr_text=Mock(), ocr_btn=Mock(), **base)
    mod.Toolbar.done(tb, img)
    tb._show_ocr_text.assert_called_once_with("字")
    tb.ocr_btn.configure.assert_not_called()
    assert tb.busy is False and tb.ocr_show_next is False
    tb2 = SimpleNamespace(_copy_ocr_text=Mock(), _show_ocr_text=Mock(), ocr_btn=Mock(), **{**base, "attributes": Mock()})
    mod.Toolbar.done(tb2, img)
    tb2._copy_ocr_text.assert_called_once_with("字")
    tb2._show_ocr_text.assert_not_called()


def test_action_text_asks_for_window():
    sel = selector()
    sel.sel_box = BOX
    mod.Selector.act(sel, "ocr")
    assert sel.master.ocr_show_next is True


@pytest.mark.integration
def test_real_ocr_reads_text():
    from PIL import ImageDraw, ImageFont
    img = Image.new("RGB", (900, 160), "white")
    ImageDraw.Draw(img).text((30, 40), "文字辨識測試", fill="black", font=ImageFont.truetype(r"C:\Windows\Fonts\msjh.ttc", 48))
    assert "文字辨識" in mod.文字辨識.ocr_image(img)


# --- 錄影中又從框選工具排按「⏺ 錄影」（2026-11-07 查到）---
# 原本 done() 不看是不是已經在錄，直接再開一次：舊的 ffmpeg 和錄音被新的蓋掉，沒人收尾，那支影片存不起來

def rec_toolbar(recording=False, rec_busy=False):
    return SimpleNamespace(attributes=Mock(), ocr_next=False, ai_next=None, edit_next=False, ai_btn=None, rec_next=True,
                           copy_only_next=False, busy=True, rec_busy=rec_busy, rec_btn="錄影鈕",
                           region_rec=SimpleNamespace(is_recording=lambda: recording),
                           _selector=SimpleNamespace(region=(0, 0, 300, 200)), _start_region_record=Mock(), flash=Mock())


@pytest.mark.parametrize("recording,rec_busy", [(True, False), (False, True)])
def test_second_recording_is_not_started_over_the_first(recording, rec_busy):
    tb = rec_toolbar(recording, rec_busy)
    mod.Toolbar.done(tb, Image.new("RGB", (20, 20)))
    tb._start_region_record.assert_not_called()
    tb.flash.assert_called_once()
    assert tb.busy is False


def test_recording_starts_when_idle():
    tb = rec_toolbar()
    mod.Toolbar.done(tb, Image.new("RGB", (20, 20)))
    tb._start_region_record.assert_called_once_with((0, 0, 300, 200))
