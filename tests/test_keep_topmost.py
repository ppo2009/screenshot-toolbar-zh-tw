"""工具列背景置頂計時器測試：每 10 秒補一次 -topmost，不可 lift()／focus_force() 搶焦點（不需要顯示器）
初稿由 BuildSchool GPT-6-思考 產生（S4，J 管理員轉交），2026-10-28 審過後納入。"""
import importlib.util
import os
import sys
from importlib.machinery import SourceFileLoader
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock


MODULE_PATH = Path(__file__).resolve().parent.parent / "工具列.py"
MODULE_NAME = "_capture_keep_topmost_under_test"

LOADER = SourceFileLoader(MODULE_NAME, str(MODULE_PATH))
SPEC = importlib.util.spec_from_file_location(MODULE_NAME, MODULE_PATH, loader=LOADER)
mod = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = mod
SPEC.loader.exec_module(mod)


def _make_toolbar(alpha=1.0, busy=False):
    """建立不初始化 tkinter 的 Toolbar 測試物件"""
    toolbar = object.__new__(mod.Toolbar)
    toolbar.busy = busy
    toolbar.after = Mock()
    toolbar.attributes = Mock(return_value=alpha)
    toolbar.lift = Mock()
    toolbar.focus_force = Mock()
    toolbar._restore_if_minimized = Mock()
    toolbar._ensure_on_primary = Mock()
    toolbar._fix_dpi_scaling = Mock()
    toolbar._restore_natural_size = Mock()
    return toolbar


def test_keep_topmost_checks_dpi_scaling_each_tick():
    toolbar = _make_toolbar()
    toolbar._keep_topmost()
    toolbar._fix_dpi_scaling.assert_called_once_with()


def test_keep_topmost_restores_size_each_tick():
    toolbar = _make_toolbar()
    toolbar._keep_topmost()
    toolbar._restore_natural_size.assert_called_once_with()


def _shrink_like_windows(root, ratio=96 / 216):
    """螢幕切換時 Windows 從外面把視窗連大小一起改掉（Tk 會把它當成使用者指定的大小記住）"""
    hwnd = int(root.wm_frame(), 16)
    width, height = root.winfo_width(), root.winfo_height()
    mod.user32.SetWindowPos(mod.wintypes.HWND(hwnd), None, -30000, -30000,
                            int(width * ratio), int(height * ratio), 0x0004 | 0x0010)
    root.update()


def _real_root():
    root = mod.tk.Tk()
    root.overrideredirect(True)
    root.geometry("+-30000+-30000")
    mod.tk.Label(root, text="✂ 截圖 ✂ 截圖", font=("Microsoft JhengHei UI", 11), padx=8, pady=4).pack()
    root.update()
    return root


def _facade(root, busy=False):
    return SimpleNamespace(busy=busy, update_idletasks=root.update_idletasks, geometry=root.geometry,
                           winfo_width=root.winfo_width, winfo_height=root.winfo_height,
                           winfo_reqwidth=root.winfo_reqwidth, winfo_reqheight=root.winfo_reqheight,
                           _position_on_primary_monitor=Mock())


def test_window_shrunk_by_windows_grows_back(monkeypatch):
    """2026-11-01 實況：螢幕休眠回來後工具列只剩 225×50、45×10，字體改回來也不長回去"""
    lines = []
    monkeypatch.setattr(mod, "log", lines.append)
    root = _real_root()
    try:
        natural = (root.winfo_width(), root.winfo_height())
        _shrink_like_windows(root)
        assert root.winfo_width() < natural[0] * 0.6  # 重現：內容沒變，視窗卻停在縮小後的大小
        root.tk.call("tk", "scaling", float(root.tk.call("tk", "scaling")))
        root.update()
        assert root.winfo_width() < natural[0] * 0.6
        toolbar = _facade(root)
        mod.Toolbar._restore_natural_size(toolbar)
        root.update()
        assert (root.winfo_width(), root.winfo_height()) == natural
        toolbar._position_on_primary_monitor.assert_called_once_with()
        assert "已恢復" in lines[0]
    finally:
        root.destroy()


def test_after_restore_window_still_follows_content(monkeypatch):
    """恢復後要回到自動大小，不能又被釘死；按鈕文字變長時才不會被切掉"""
    monkeypatch.setattr(mod, "log", lambda text: None)
    root = _real_root()
    try:
        _shrink_like_windows(root)
        mod.Toolbar._restore_natural_size(_facade(root))
        root.update()
        before = root.winfo_width()
        root.winfo_children()[0].configure(text="✂ 截圖 ✂ 截圖 ✂ 截圖 ✂ 截圖")
        root.update()
        assert root.winfo_width() > before * 1.3
    finally:
        root.destroy()


def _sized_toolbar(have, want, busy=False):
    return SimpleNamespace(busy=busy, update_idletasks=Mock(), geometry=Mock(), _position_on_primary_monitor=Mock(),
                           winfo_width=lambda: have[0], winfo_height=lambda: have[1],
                           winfo_reqwidth=lambda: want[0], winfo_reqheight=lambda: want[1])


def test_small_width_change_does_not_move_toolbar():
    """錄影計時、提示文字讓按鈕變寬一點，不能把使用者拖好的工具列搬回預設位置"""
    toolbar = _sized_toolbar((518, 112), (530, 112))
    mod.Toolbar._restore_natural_size(toolbar)
    toolbar.geometry.assert_not_called()
    toolbar._position_on_primary_monitor.assert_not_called()


def test_restore_waits_while_busy():
    toolbar = _sized_toolbar((225, 50), (518, 112), busy=True)
    mod.Toolbar._restore_natural_size(toolbar)
    toolbar.geometry.assert_not_called()


def test_window_grown_by_windows_also_restores(monkeypatch):
    monkeypatch.setattr(mod, "log", lambda text: None)
    toolbar = _sized_toolbar((1166, 252), (518, 112))
    mod.Toolbar._restore_natural_size(toolbar)
    toolbar.geometry.assert_called_once_with("")


def test_second_launch_is_detected_and_released_on_exit():
    """同時開兩支會疊在一起、後開的快捷鍵註冊不到（2026-11-01 實況：兩支疊在同一個位置）"""
    name = f"截圖工具列_測試_{os.getpid()}"
    assert mod.already_running(name) is False
    assert mod.already_running(name) is True


def test_main_exits_when_already_running():
    src = MODULE_PATH.read_text(encoding="utf-8")
    assert 'result, waited = claim_single_instance(mutex_exists=_mutex_probe)' in src
    assert 'elif result == "ok":' in src and "app = Toolbar()" in src


def test_rescale_widget_fonts_makes_existing_labels_bigger():
    """2026-10-30 實況：開機時用 96 DPI 排版，螢幕實際 225%，工具列縮成一小條"""
    root = mod.tk.Tk()
    try:
        root.overrideredirect(True)
        root.geometry("+-30000+-30000")
        root.tk.call("tk", "scaling", 96 / 72)
        label = mod.tk.Label(root, text="✂ 截圖", font=("Microsoft JhengHei UI", 11))
        label.pack()
        menu = mod.tk.Menu(root, tearoff=0, font=("Microsoft JhengHei UI", 11))
        root.update()
        small = label.winfo_reqheight()
        mod.rescale_widget_fonts(root, 216 / 72)
        root.update()
        assert label.winfo_reqheight() > small * 1.6
        assert abs(float(root.tk.call("tk", "scaling")) - 3.0) < 0.01
        assert "Microsoft JhengHei UI" in str(menu.cget("font"))
    finally:
        root.destroy()


def _dpi_toolbar(monkeypatch, dpi, scaling, busy=False, font_scaling=None):
    monkeypatch.setattr(mod, "user32", SimpleNamespace(GetDpiForWindow=lambda h: dpi))
    calls = []
    monkeypatch.setattr(mod, "rescale_widget_fonts", lambda root, s: calls.append(round(s, 2)))
    monkeypatch.setattr(mod, "log", lambda t: None)
    toolbar = object.__new__(mod.Toolbar)
    toolbar.busy = busy
    toolbar.wm_frame = lambda: "0x1234"
    toolbar.update_idletasks = lambda: None
    toolbar.tk_sets = []
    toolbar.tk = SimpleNamespace(call=lambda *a: scaling if len(a) == 2 else toolbar.tk_sets.append(round(a[2], 2)))
    toolbar._position_on_primary_monitor = Mock()
    if font_scaling is not None:
        toolbar._font_scaling = font_scaling
    return toolbar, calls


def test_fix_dpi_scaling_uses_font_scaling_after_display_change(monkeypatch):
    """踩坑 34：螢幕關掉再開，Tk 把 tk scaling 改回 3.0，但字還是 1.33 排的；要照字的實際縮放判斷"""
    toolbar, calls = _dpi_toolbar(monkeypatch, dpi=216, scaling=2.996, font_scaling=1.333)
    mod.Toolbar._fix_dpi_scaling(toolbar)
    assert calls == [3.0]
    assert toolbar._font_scaling == 3.0
    toolbar._position_on_primary_monitor.assert_called_once_with()


def test_fix_dpi_scaling_puts_tk_scaling_back_when_only_tk_drifted(monkeypatch):
    """字是對的、只有 Tk 縮放被改掉：調回來就好，不重排、不搬工具列"""
    toolbar, calls = _dpi_toolbar(monkeypatch, dpi=216, scaling=1.333, font_scaling=3.0)
    mod.Toolbar._fix_dpi_scaling(toolbar)
    assert calls == []
    assert toolbar.tk_sets == [3.0]
    toolbar._position_on_primary_monitor.assert_not_called()


def test_fix_dpi_scaling_retries_when_rescale_fails(monkeypatch):
    """重排中途出錯不能記成已修好，下一次檢查要再修"""
    toolbar, _ = _dpi_toolbar(monkeypatch, dpi=216, scaling=2.996, font_scaling=1.333)
    monkeypatch.setattr(mod, "rescale_widget_fonts", Mock(side_effect=RuntimeError("boom")))
    mod.Toolbar._fix_dpi_scaling(toolbar)
    assert toolbar._font_scaling == 1.333
    mod.Toolbar._fix_dpi_scaling(toolbar)
    assert mod.rescale_widget_fonts.call_count == 2


def test_display_change_then_fix_restores_real_label_size(monkeypatch):
    """真的 Tk：字照 1.33 排好 → 送 WM_DISPLAYCHANGE（Tk 會自己改 tk scaling）→ 檢查要把字長回 3.0"""
    import ctypes
    from ctypes import wintypes
    real_user32 = ctypes.windll.user32
    real_user32.SendMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    root = mod.tk.Tk()
    try:
        root.overrideredirect(True)
        root.geometry("+-30000+-30000")
        label = mod.tk.Label(root, text="✂ 截圖", font=("Microsoft JhengHei UI", 11))
        label.pack()
        mod.rescale_widget_fonts(root, 96 / 72)
        small = label.winfo_reqheight()
        real_user32.SendMessageW(int(root.wm_frame(), 16), 0x007E, 32, (1440 << 16) | 3440)
        root.update()
        assert label.winfo_reqheight() == small  # Tk 改了縮放，字卻沒跟著變
        monkeypatch.setattr(mod, "user32", SimpleNamespace(GetDpiForWindow=lambda h: 216))
        monkeypatch.setattr(mod, "log", lambda t: None)
        root.busy = False
        root._font_scaling = 96 / 72
        root._position_on_primary_monitor = lambda: None
        mod.Toolbar._fix_dpi_scaling(root)
        root.update()
        assert label.winfo_reqheight() > small * 1.6
    finally:
        root.destroy()


def test_fix_dpi_scaling_rescales_when_fonts_too_small(monkeypatch):
    toolbar, calls = _dpi_toolbar(monkeypatch, dpi=216, scaling=1.333)
    mod.Toolbar._fix_dpi_scaling(toolbar)
    assert calls == [3.0]
    toolbar._position_on_primary_monitor.assert_called_once_with()


def test_fix_dpi_scaling_leaves_correct_scaling_alone(monkeypatch):
    toolbar, calls = _dpi_toolbar(monkeypatch, dpi=216, scaling=2.996)
    mod.Toolbar._fix_dpi_scaling(toolbar)
    assert calls == []


def test_fix_dpi_scaling_waits_while_editing(monkeypatch):
    """編輯視窗開著時不動，等關掉後下一次檢查再修"""
    toolbar, calls = _dpi_toolbar(monkeypatch, dpi=216, scaling=1.333, busy=True)
    mod.Toolbar._fix_dpi_scaling(toolbar)
    assert calls == []


def test_keep_topmost_checks_primary_monitor_each_tick():
    toolbar = _make_toolbar()
    toolbar._keep_topmost()
    toolbar._ensure_on_primary.assert_called_once_with()


def _placed_toolbar(monkeypatch, x, y):
    """主螢幕 1529×640；副螢幕在左邊（負座標）"""
    monkeypatch.setattr(mod, "user32", SimpleNamespace(GetSystemMetrics=lambda i: 1529 if i == 0 else 640))
    logs = []
    monkeypatch.setattr(mod, "log", logs.append)
    toolbar = object.__new__(mod.Toolbar)
    toolbar.winfo_x = lambda: x
    toolbar.winfo_y = lambda: y
    toolbar.winfo_width = lambda: 216
    toolbar.winfo_height = lambda: 24
    toolbar._position_on_primary_monitor = Mock()
    return toolbar, logs


def test_toolbar_mostly_off_right_edge_is_brought_back(monkeypatch):
    """左上角還在螢幕內、但整條大半在螢幕外，也要搬回（PR 審查 2026-10-30）"""
    toolbar, _ = _placed_toolbar(monkeypatch, 1500, 600)
    mod.Toolbar._ensure_on_primary(toolbar)
    toolbar._position_on_primary_monitor.assert_called_once_with()


def test_pinned_position_is_clamped_by_real_toolbar_size(monkeypatch, tmp_path):
    """釘選位置靠右下時，用工具列實際大小夾回螢幕內，不能只留 80 像素（PR 審查 2026-10-30）"""
    pos = tmp_path / "toolbar_pos.json"
    pos.write_text('{"pinned": true, "x": 3400, "y": 1430}', encoding="utf-8")
    monkeypatch.setattr(mod, "TOOLBAR_POS_FILE", str(pos))
    monkeypatch.setattr(mod, "user32", SimpleNamespace(GetSystemMetrics=lambda i: 3440 if i == 0 else 1440))
    tb = object.__new__(mod.Toolbar)
    tb.update_idletasks = lambda: None
    tb.winfo_reqwidth, tb.winfo_reqheight = (lambda: 486), (lambda: 54)
    tb._pin_var, tb.grip, tb.geometry = Mock(), Mock(), Mock()
    mod.Toolbar._position_on_primary_monitor(tb)
    tb.geometry.assert_called_once_with(f"+{3440 - 486}+{1440 - 54}")


def test_toolbar_moved_to_secondary_monitor_is_brought_back(monkeypatch):
    """2026-10-29 實況：螢幕休眠後工具列被 Windows 搬到副螢幕 (-610,1221)"""
    toolbar, logs = _placed_toolbar(monkeypatch, -610, 1221)
    mod.Toolbar._ensure_on_primary(toolbar)
    toolbar._position_on_primary_monitor.assert_called_once_with()
    assert "已搬回主螢幕" in logs[0]


def test_toolbar_on_primary_monitor_is_left_alone(monkeypatch):
    toolbar, logs = _placed_toolbar(monkeypatch, 1043, 609)
    mod.Toolbar._ensure_on_primary(toolbar)
    toolbar._position_on_primary_monitor.assert_not_called()
    assert logs == []


def test_ensure_on_primary_errors_do_not_escape(monkeypatch):
    toolbar, _ = _placed_toolbar(monkeypatch, -610, 1221)
    toolbar._position_on_primary_monitor = Mock(side_effect=RuntimeError("tk gone"))
    mod.Toolbar._ensure_on_primary(toolbar)


def test_keep_topmost_schedules_next_call_after_10000_ms():
    toolbar = _make_toolbar()
    toolbar._keep_topmost()
    toolbar.after.assert_called_once_with(10000, toolbar._keep_topmost)


def test_keep_topmost_does_not_call_lift():
    toolbar = _make_toolbar()
    toolbar._keep_topmost()
    toolbar.lift.assert_not_called()


def test_keep_topmost_does_not_call_focus_force():
    toolbar = _make_toolbar()
    toolbar._keep_topmost()
    toolbar.focus_force.assert_not_called()


def test_keep_topmost_restores_alpha_when_low_and_not_busy():
    toolbar = _make_toolbar(alpha=0.4, busy=False)
    toolbar._keep_topmost()
    toolbar.attributes.assert_any_call("-alpha", 1)


def test_keep_topmost_does_not_restore_alpha_when_busy():
    toolbar = _make_toolbar(alpha=0.4, busy=True)
    toolbar._keep_topmost()
    assert not any(call.args == ("-alpha", 1) for call in toolbar.attributes.call_args_list)


def test_keep_topmost_does_not_change_alpha_when_alpha_is_at_least_half():
    toolbar = _make_toolbar(alpha=0.5)
    toolbar._keep_topmost()
    assert not any(call.args == ("-alpha", 1) for call in toolbar.attributes.call_args_list)


def test_keep_topmost_does_not_reschedule_when_attributes_raises():
    toolbar = _make_toolbar()
    toolbar.attributes = Mock(side_effect=RuntimeError("attributes failed"))
    toolbar._keep_topmost()
    toolbar.after.assert_not_called()
