import importlib.util
import ctypes
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from PIL import Image, ImageStat
import 圖片標注  # noqa: E402  拆檔後名字在這個檔（2026-11-14）


MODULE_PATH = Path(__file__).resolve().parents[1] / "工具列.py"
SPEC = importlib.util.spec_from_file_location("capture_regressions", MODULE_PATH)
mod = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(mod)


def test_moved_mosaic_renders_after_fractional_drag():
    editor = object.__new__(mod.Editor)
    editor.ops = [{"kind": "mosaic", "box": (10, 10, 40, 40)}]
    editor._shift_op(0, 0.5, 1.5)
    base = Image.new("RGB", (64, 64), "white")
    for coordinate in range(10, 42):
        base.putpixel((coordinate, 20), (0, 0, 0))

    result = 圖片標注.render_ops(base, editor.ops)

    assert result.size == (64, 64)
    assert result.tobytes() != base.tobytes()


def test_save_as_includes_uncommitted_text(tmp_path, monkeypatch):
    editor = object.__new__(mod.Editor)
    editor.base = Image.new("RGB", (160, 80), "white")
    editor.ops = []
    editor._undo_stack = []
    editor.color = "#FF0000"
    editor.width = 6
    editor._text_img_pos = (5, 5)
    editor._text_win = 1
    editor._text_entry = SimpleNamespace(
        get=lambda *args: "待存文字", destroy=lambda: None)
    editor.canvas = SimpleNamespace(delete=lambda *args: None)
    editor.redraw = lambda: None
    editor.title = lambda *args: None
    output_path = tmp_path / "text.png"
    monkeypatch.setattr(mod.編輯畫面, "SAVE_DIR", str(tmp_path))  # 另存新檔在 編輯畫面.py（拆檔第 5 批）
    monkeypatch.setattr(mod.編輯畫面.filedialog, "asksaveasfilename", lambda **kwargs: str(output_path))

    editor.save_as()

    with Image.open(output_path) as saved:
        assert saved.tobytes() != editor.base.tobytes()
    assert editor.ops[0]["text"] == "待存文字"


def make_toolbar():
    toolbar = object.__new__(mod.Toolbar)
    toolbar.busy = True
    toolbar._selector = None
    toolbar.copy_only_next = False
    toolbar.edit_tool_next = None
    toolbar.ocr_show_next = False
    toolbar.save_file = SimpleNamespace(get=lambda: True)
    toolbar.save_desktop = SimpleNamespace(get=lambda: False)  # 桌面那份在 test_desktop_copy.py 測
    toolbar.hide_on_capture = SimpleNamespace(get=lambda: False)
    toolbar.flash = Mock()
    toolbar.withdraw = Mock()
    toolbar.deiconify = Mock()
    toolbar.attributes = Mock()
    toolbar.btn = object()
    toolbar.winfo_id = lambda: 4321
    toolbar._pin_var = SimpleNamespace(set=lambda v: None)
    toolbar._pinned = False
    toolbar.grip = SimpleNamespace(configure=lambda **kw: None)
    toolbar.quick_ai_btn = SimpleNamespace(configure=lambda **kw: None)
    toolbar._last_ai_mode = "白話解釋"
    toolbar.ai_next = None
    toolbar.ai_btn = None
    toolbar.rec_next = False
    toolbar.winfo_x = lambda: 100
    toolbar.winfo_y = lambda: 100
    toolbar.geometry = Mock()
    return toolbar


@pytest.mark.parametrize("full_screen", [False, True])
def test_captures_with_identical_timestamps_keep_both_images(tmp_path, monkeypatch, full_screen):
    toolbar = make_toolbar()
    monkeypatch.setattr(mod, "SAVE_DIR", str(tmp_path))
    monkeypatch.setattr(mod, "datetime", SimpleNamespace(now=lambda: datetime(2026, 10, 22, 12)))
    monkeypatch.setattr(mod, "copy_image_to_clipboard", lambda image, owner: True)
    monkeypatch.setattr(mod.winsound, "MessageBeep", lambda *args: None)

    for color in ("red", "blue"):
        image = Image.new("RGB", (8, 8), color)
        if full_screen:
            monkeypatch.setattr(mod, "grab_cursor_monitor", lambda: image)  # noqa: B023  同一輪就用掉
            toolbar._grab_full()
        else:
            toolbar._finish_capture(image)

    captures = list(tmp_path.glob("*.png"))
    assert len(captures) == 2
    colors = set()
    for capture in captures:
        with Image.open(capture) as saved:
            colors.add(saved.getpixel((0, 0)))
    assert colors == {(255, 0, 0), (0, 0, 255)}


@pytest.mark.parametrize("save_file", [True, False])
@pytest.mark.parametrize("full_screen", [False, True])
def test_busy_clipboard_does_not_report_copied(tmp_path, monkeypatch, save_file, full_screen):
    toolbar = make_toolbar()
    toolbar.save_file = SimpleNamespace(get=lambda: save_file)
    monkeypatch.setattr(mod, "SAVE_DIR", str(tmp_path))
    monkeypatch.setattr(mod, "copy_image_to_clipboard", lambda image, owner: False)
    monkeypatch.setattr(mod.winsound, "MessageBeep", lambda *args: None)

    image = Image.new("RGB", (8, 8), "red")
    if full_screen:
        monkeypatch.setattr(mod, "grab_cursor_monitor", lambda: image)
        toolbar._grab_full()
    else:
        toolbar._finish_capture(image)

    assert toolbar.busy is False
    assert "已複製" not in toolbar.flash.call_args.args[0]
    assert "複製失敗" in toolbar.flash.call_args.args[0]
    assert len(list(tmp_path.glob("*.png"))) == int(save_file)


@pytest.mark.parametrize("failure", ["allocate", "lock", "open", "empty", "transfer", None])
def test_clipboard_memory_failures_are_reported_and_released(monkeypatch, failure):
    buffer = ctypes.create_string_buffer(4096)
    kernel = SimpleNamespace(
        GlobalAlloc=Mock(return_value=0 if failure == "allocate" else 123),
        GlobalLock=Mock(return_value=0 if failure == "lock" else ctypes.addressof(buffer)),
        GlobalUnlock=Mock(return_value=1),
        GlobalFree=Mock(return_value=0))
    clipboard = SimpleNamespace(
        OpenClipboard=Mock(return_value=0 if failure == "open" else 1),
        EmptyClipboard=Mock(return_value=0 if failure == "empty" else 1),
        SetClipboardData=Mock(return_value=0 if failure == "transfer" else 123),
        CloseClipboard=Mock(return_value=1))
    original_memmove = ctypes.memmove

    def checked_memmove(destination, source, size):
        if not destination:
            raise RuntimeError("測試攔截無效指標，避免程序崩潰")
        return original_memmove(destination, source, size)

    monkeypatch.setattr(mod, "kernel32", kernel)
    monkeypatch.setattr(mod, "user32", clipboard)
    monkeypatch.setattr(mod.ctypes, "memmove", checked_memmove)
    monkeypatch.setattr(mod.time, "sleep", lambda seconds: None)

    copied = mod.copy_image_to_clipboard(Image.new("RGB", (8, 8), "red"), 4321)

    assert copied is (failure is None)
    if failure in ("lock", "open", "empty", "transfer"):
        kernel.GlobalFree.assert_called_once_with(123)
    else:
        kernel.GlobalFree.assert_not_called()
    if failure in ("allocate", "lock", "open"):
        clipboard.CloseClipboard.assert_not_called()
        clipboard.EmptyClipboard.assert_not_called()
    else:
        clipboard.CloseClipboard.assert_called_once()
    if failure is None:
        assert buffer.raw[40:43] == bytes((0, 0, 255))
        clipboard.OpenClipboard.assert_called_once_with(4321)


def test_capture_supplies_a_window_owner_to_clipboard(tmp_path, monkeypatch):
    toolbar = make_toolbar()
    monkeypatch.setattr(mod, "SAVE_DIR", str(tmp_path))
    received_owners = []

    def copy_with_owner(image, owner=None):
        received_owners.append(owner)
        return bool(owner)

    monkeypatch.setattr(mod, "copy_image_to_clipboard", copy_with_owner)

    toolbar._finish_capture(Image.new("RGB", (8, 8), "red"))

    assert received_owners == [4321]
    assert "已複製" in toolbar.flash.call_args.args[0]


@pytest.mark.parametrize("hide_toolbar", [False, True])
def test_selector_failure_restores_toolbar_and_allows_retry(monkeypatch, hide_toolbar):
    toolbar = make_toolbar()
    toolbar.busy = False
    toolbar.hide_on_capture = SimpleNamespace(get=lambda: hide_toolbar)
    toolbar.after = lambda delay, callback: callback()

    def fail_selector(*args):
        raise OSError("測試擷取失敗")

    monkeypatch.setattr(mod, "Selector", fail_selector)

    toolbar.capture()

    assert toolbar.busy is False
    toolbar.attributes.assert_any_call("-alpha", 1)
    assert "失敗" in toolbar.flash.call_args.args[0]


@pytest.mark.parametrize("full_screen", [False, True])
def test_save_failure_is_reported_without_escaping(monkeypatch, full_screen):
    toolbar = make_toolbar()
    image = Image.new("RGB", (8, 8), "red")

    def fail_save(image):
        raise PermissionError("測試無法寫入")

    monkeypatch.setattr(mod, "save_capture_image", fail_save)
    monkeypatch.setattr(mod, "copy_image_to_clipboard", lambda image, owner: True)
    monkeypatch.setattr(mod, "grab_cursor_monitor", lambda: image)
    monkeypatch.setattr(mod.winsound, "MessageBeep", lambda *args: None)

    if full_screen:
        toolbar._grab_full()
    else:
        toolbar._finish_capture(image)

    assert toolbar.busy is False
    assert "存檔失敗" in toolbar.flash.call_args.args[0]


def test_escape_destroys_cancelled_text_widget():
    editor = object.__new__(mod.Editor)
    destroyed = []
    editor._text_entry = SimpleNamespace(destroy=lambda: destroyed.append(True))
    editor._text_win = 1
    editor.canvas = SimpleNamespace(delete=lambda *args: None, focus_set=lambda: None)

    editor._on_escape()

    assert destroyed == [True]
    assert editor._text_entry is None


def test_full_screen_grab_failure_restores_toolbar(monkeypatch):
    toolbar = make_toolbar()

    def fail_grab():
        raise OSError("測試擷取失敗")

    monkeypatch.setattr(mod, "grab_cursor_monitor", fail_grab)

    toolbar._grab_full()

    assert toolbar.busy is False
    toolbar.attributes.assert_any_call("-alpha", 1)
    assert "擷取失敗" in toolbar.flash.call_args.args[0]


@pytest.mark.parametrize("failure", ["clipboard", "both"])
def test_clipboard_exceptions_still_attempt_save(tmp_path, monkeypatch, failure):
    toolbar = make_toolbar()
    monkeypatch.setattr(mod, "SAVE_DIR", str(tmp_path))

    def fail_copy(image, owner):
        raise OSError("測試剪貼簿失敗")

    def fail_save(image):
        raise PermissionError("測試無法寫入")

    monkeypatch.setattr(mod, "copy_image_to_clipboard", fail_copy)
    if failure == "both":
        monkeypatch.setattr(mod, "save_capture_image", fail_save)

    toolbar._finish_capture(Image.new("RGB", (8, 8), "red"))

    assert toolbar.busy is False
    assert "複製" in toolbar.flash.call_args.args[0]
    assert "失敗" in toolbar.flash.call_args.args[0]
    assert len(list(tmp_path.glob("*.png"))) == int(failure == "clipboard")


def test_hidden_toolbar_and_editor_initialize_and_save_text(tmp_path, monkeypatch):
    root_init = mod.tk.Tk.__init__
    window_init = mod.tk.Toplevel.__init__
    monkeypatch.setattr(mod.user32.GetMonitorInfoW, "argtypes",
                        [mod.wintypes.HANDLE, ctypes.POINTER(mod.螢幕視窗.MONITORINFO)])

    def hidden_root_init(widget, *args, **kwargs):
        root_init(widget, *args, **kwargs)
        widget.withdraw()

    def hidden_window_init(widget, *args, **kwargs):
        window_init(widget, *args, **kwargs)
        widget.withdraw()

    monkeypatch.setattr(mod.tk.Tk, "__init__", hidden_root_init)
    monkeypatch.setattr(mod.tk.Toplevel, "__init__", hidden_window_init)
    monkeypatch.setattr(mod.tk.Misc, "focus_force", lambda widget: None)
    monkeypatch.setattr(mod.Toolbar, "_hotkey_loop", lambda toolbar: None)
    monkeypatch.setattr(mod.Toolbar, "_start_tray", lambda toolbar: None)  # 不在董事長的系統匣真的加圖示
    monkeypatch.setattr(mod, "SAVE_DIR", str(tmp_path))
    monkeypatch.setattr(mod.編輯畫面, "SAVE_DIR", str(tmp_path))  # 編輯畫面另存新檔也要換
    output_path = tmp_path / "hidden-text.png"
    monkeypatch.setattr(mod.編輯畫面.filedialog, "asksaveasfilename", lambda **kwargs: str(output_path))
    toolbar = mod.Toolbar()
    try:
        editor = mod.Editor(toolbar, Image.new("RGB", (180, 90), "white"), lambda image: None)
        assert toolbar.state() == "withdrawn"
        assert editor.state() == "withdrawn"
        editor._start_inline_text(10, 10, (10, 10))
        editor._text_entry.insert("1.0", "隱藏驗證")
        editor.save_as()
        with Image.open(output_path) as saved:
            assert saved.tobytes() != editor.base.tobytes()
        editor._start_inline_text(20, 20, (20, 20))
        cancelled_entry = editor._text_entry
        editor._on_escape()
        assert cancelled_entry.winfo_exists() == 0
    finally:
        toolbar.destroy()


# ---------------------------------------------------------------------------
# _fix_ocr_line：修正 OCR 常見誤讀
# ---------------------------------------------------------------------------

def test_fix_phone_number_dash():
    # 電話號碼的「一」被辨識成連字號
    assert mod.文字辨識._fix_ocr_line("02一3456一7890") == "02-3456-7890"

def test_fix_cjk_dash_becomes_chinese_one():
    # 中文詞之間的 - 應還原成「一」
    assert mod.文字辨識._fix_ocr_line("下 - 步") == "下一步"
    assert mod.文字辨識._fix_ocr_line("下－步") == "下一步"
    assert mod.文字辨識._fix_ocr_line("下—步") == "下一步"

def test_fix_number_comma_spacing():
    # 千分位逗號前後的空格
    assert mod.文字辨識._fix_ocr_line("14 , 977") == "14,977"
    assert mod.文字辨識._fix_ocr_line("14，977") == "14,977"

def test_fix_spaced_digit_before_thousands():
    # 「1 8,988」→「18,988」
    assert mod.文字辨識._fix_ocr_line("1 8,988") == "18,988"

def test_fix_cjk_comma_fullwidth():
    # 中文句子裡的半形逗號改全形
    assert mod.文字辨識._fix_ocr_line("好,吃") == "好，吃"
    assert mod.文字辨識._fix_ocr_line("好 , 吃") == "好，吃"

def test_fix_cjk_colon_fullwidth():
    # 中文後的冒號改全形
    assert mod.文字辨識._fix_ocr_line("上一回合 : 13") == "上一回合：13"
    assert mod.文字辨識._fix_ocr_line("回合:13") == "回合：13"

def test_fix_percent_space():
    assert mod.文字辨識._fix_ocr_line("24 %") == "24%"
    assert mod.文字辨識._fix_ocr_line("100 %") == "100%"

def test_fix_cjk_internal_spaces_removed():
    # 「測 試 文 字」→「測試文字」
    assert mod.文字辨識._fix_ocr_line("測 試 文 字") == "測試文字"
    assert mod.文字辨識._fix_ocr_line("天 然 維 生 素") == "天然維生素"

def test_fix_mixed_cjk_latin_spaces_preserved():
    # 中英文之間的空格不能被吃掉
    assert mod.文字辨識._fix_ocr_line("維生素 E-400") == "維生素 E-400"
    assert mod.文字辨識._fix_ocr_line("NOW Foods 天然維生素 E") == "NOW Foods 天然維生素 E"

def test_fix_no_change_on_clean_text():
    assert mod.文字辨識._fix_ocr_line("Hello World") == "Hello World"
    assert mod.文字辨識._fix_ocr_line("100%") == "100%"
    assert mod.文字辨識._fix_ocr_line("Naturally Sourced Vitamin E") == "Naturally Sourced Vitamin E"

def test_fix_empty_string():
    assert mod.文字辨識._fix_ocr_line("") == ""

def test_fix_whitespace_only_unchanged():
    # 純空白行沒有 CJK 字，不應被更動
    assert mod.文字辨識._fix_ocr_line("   ") == "   "
    assert mod.文字辨識._fix_ocr_line("\t") == "\t"
    assert mod.文字辨識._fix_ocr_line("\n") == "\n"

def test_fix_multiple_consecutive_cjk_spaces():
    # CJK 字之間有多個空格，全部要壓縮掉
    assert mod.文字辨識._fix_ocr_line("天  然") == "天然"
    assert mod.文字辨識._fix_ocr_line("天   然") == "天然"
    assert mod.文字辨識._fix_ocr_line("測  試  文  字") == "測試文字"

def test_fix_fullwidth_hyphen_between_digits():
    # 全形連字號（U+FF0D）在數字之間應轉成半形 -
    assert mod.文字辨識._fix_ocr_line("02－3456") == "02-3456"
    assert mod.文字辨識._fix_ocr_line("02－3456－7890") == "02-3456-7890"

def test_fix_double_em_dash_between_cjk_not_replaced():
    # 連續兩個 em dash：lookbehind=CJK 但 lookahead=dash，不是 CJK，不觸發替換
    assert mod.文字辨識._fix_ocr_line("甲——乙") == "甲——乙"

def test_fix_fullwidth_dash_adjacent_no_space():
    # 全形減號緊鄰 CJK，中間無空格，仍應替換成「一」
    assert mod.文字辨識._fix_ocr_line("下－步") == "下一步"
    assert mod.文字辨識._fix_ocr_line("下—步") == "下一步"

def test_fix_fullwidth_comma_between_digits_not_thousands_unchanged():
    # 全形逗號在數字之間，但不是千分位格式（後跟非 3 位數），應原樣保留
    assert mod.文字辨識._fix_ocr_line("5，6") == "5，6"      # 後跟 1 位
    assert mod.文字辨識._fix_ocr_line("10，20") == "10，20"  # 後跟 2 位
    assert mod.文字辨識._fix_ocr_line("1，2345") == "1，2345" # 後跟 4 位（超過 3 位）

def test_fix_ascii_hyphen_between_digits_unchanged():
    # 數字之間的 ASCII 半形連字號（-）不屬於任何替換規則，應原樣保留
    assert mod.文字辨識._fix_ocr_line("02-3456") == "02-3456"
    assert mod.文字辨識._fix_ocr_line("1-800-555-1234") == "1-800-555-1234"
    assert mod.文字辨識._fix_ocr_line("pH-7") == "pH-7"

def test_fix_tab_between_cjk_removed():
    # \s+ 包含 tab，CJK 字之間的 tab 應被吃掉
    assert mod.文字辨識._fix_ocr_line("天\t然") == "天然"
    assert mod.文字辨識._fix_ocr_line("測\t試\t文\t字") == "測試文字"


# ---------------------------------------------------------------------------
# _preprocess_for_ocr：圖片前處理管線
# ---------------------------------------------------------------------------

def test_preprocess_dark_background_inverted():
    # 深色背景（平均亮度 < 128）應被反白，輸出以亮背景呈現
    dark = Image.new("RGB", (120, 60), (15, 15, 15))
    result = mod.文字辨識._preprocess_for_ocr(dark)
    mean = ImageStat.Stat(result.convert("L")).mean[0]
    assert mean > 128, f"深色背景反白後平均亮度應 > 128，實際 {mean:.1f}"

def test_preprocess_light_background_not_inverted():
    light = Image.new("RGB", (120, 60), (240, 240, 240))
    result = mod.文字辨識._preprocess_for_ocr(light)
    mean = ImageStat.Stat(result.convert("L")).mean[0]
    assert mean > 128, f"淺色背景不應被反白，平均亮度應 > 128，實際 {mean:.1f}"

def test_preprocess_small_image_scaled_to_cap():
    # 小圖（100×50）長邊 100px → k = min(2.5, 2500/100) = 2.5
    small = Image.new("RGB", (100, 50), "white")
    result = mod.文字辨識._preprocess_for_ocr(small)
    assert result.width == 250
    assert result.height == 125

def test_preprocess_medium_image_scaled_up():
    # 長邊 1000px → k = min(2.5, 2500/1000) = 2.5
    img = Image.new("RGB", (1000, 400), "white")
    result = mod.文字辨識._preprocess_for_ocr(img)
    assert result.width == 2500
    assert result.height == 1000

def test_preprocess_large_image_partial_scale():
    # 長邊 2000px → k = min(2.5, 2500/2000) = 1.25
    large = Image.new("RGB", (2000, 800), "white")
    result = mod.文字辨識._preprocess_for_ocr(large)
    assert result.width == 2500

def test_preprocess_huge_image_not_downscaled():
    # 長邊超過 2500px → k = 1.0，不縮小
    huge = Image.new("RGB", (3000, 1000), "white")
    result = mod.文字辨識._preprocess_for_ocr(huge)
    assert result.width == 3000

def test_preprocess_returns_rgb():
    img = Image.new("RGB", (200, 100), "white")
    result = mod.文字辨識._preprocess_for_ocr(img)
    assert result.mode == "RGB"


# ---------------------------------------------------------------------------
# ocr_image：整合測試（mock subprocess）
# ---------------------------------------------------------------------------

def test_ocr_image_returns_text_from_powershell(monkeypatch):
    raw = ["天然維生素 E", "Naturally Sourced Vitamin E", "250 顆 / 瓶"]

    def fake_run(args, **kwargs):
        txt_path = args[-2]   # ["powershell", ..., png, txt, "zh-Hant-TW"]
        Path(txt_path).write_text("\n".join(raw), encoding="utf-8")

    monkeypatch.setattr(mod.文字辨識.subprocess, "run", fake_run)
    result = mod.文字辨識.ocr_image(Image.new("RGB", (400, 200), "white"))
    assert "天然維生素 E" in result
    assert "Naturally Sourced Vitamin E" in result
    assert "250 顆 / 瓶" in result

def test_ocr_image_raises_when_subprocess_writes_nothing(monkeypatch):
    monkeypatch.setattr(mod.文字辨識.subprocess, "run", lambda *a, **kw: None)
    with pytest.raises(RuntimeError, match="沒有結果"):
        mod.文字辨識.ocr_image(Image.new("RGB", (100, 50), "white"))

def test_ocr_image_raises_when_powershell_exits_ok_but_no_output(monkeypatch):
    # PowerShell 回傳 returncode=0（正常結束），但沒有實際寫出 txt 檔
    # 例如 OCR 引擎無輸出、靜默略過，out.txt 不存在
    completed = mod.文字辨識.subprocess.CompletedProcess(args=[], returncode=0, stdout="", stderr="")
    monkeypatch.setattr(mod.文字辨識.subprocess, "run", lambda *a, **kw: completed)
    with pytest.raises(RuntimeError, match="沒有結果"):
        mod.文字辨識.ocr_image(Image.new("RGB", (100, 50), "white"))

def test_ocr_image_applies_fix_to_each_line(monkeypatch):
    # 確認 fix 有套在每一行（CJK 空格拿掉、冒號全形化）
    raw = ["測 試 文 字", "上一回合 : 13"]

    def fake_run(args, **kwargs):
        Path(args[-2]).write_text("\n".join(raw), encoding="utf-8")

    monkeypatch.setattr(mod.文字辨識.subprocess, "run", fake_run)
    result = mod.文字辨識.ocr_image(Image.new("RGB", (200, 100), "white"))
    assert "測試文字" in result
    assert "上一回合：13" in result

def test_ocr_image_multiline_fix_applied_per_line_and_count_preserved(monkeypatch):
    # 三行混排：中文行、英文行、數字行
    # 每行各自套用 _fix_ocr_line，行數不能增減
    raw = [
        "天 然 維 生 素",          # 中文行：CJK 空格要拿掉
        "Naturally Sourced Vitamin E",  # 英文行：不變
        "14，977 個 %",             # 數字行：千分位全形逗號→半形；% 前空格只有緊鄰數字才拿掉，「個 %」保留
    ]

    def fake_run(args, **kwargs):
        Path(args[-2]).write_text("\n".join(raw), encoding="utf-8")

    monkeypatch.setattr(mod.文字辨識.subprocess, "run", fake_run)
    result = mod.文字辨識.ocr_image(Image.new("RGB", (400, 150), "white"))
    lines = result.splitlines()

    assert len(lines) == 3, f"行數應為 3，實際 {len(lines)}"
    assert lines[0] == "天然維生素"
    assert lines[1] == "Naturally Sourced Vitamin E"
    assert lines[2] == "14,977 個 %"


def test_toolbar_starts_inside_primary_work_area(monkeypatch):
    toolbar = make_toolbar()
    toolbar.update_idletasks = lambda: None

    def sys_params_info(action, param, pvParam, fWinIni):
        rect = pvParam._obj
        rect.left, rect.top, rect.right, rect.bottom = 0, 0, 3440, 1332
        return True

    monkeypatch.setattr(mod, "user32", SimpleNamespace(
        SystemParametersInfoW=sys_params_info,
        GetSystemMetrics=lambda n: 9999))
    monkeypatch.setattr(mod, "TOOLBAR_POS_FILE", "/nonexistent/toolbar_pos.json")

    toolbar.winfo_reqwidth = lambda: 673
    toolbar.winfo_reqheight = lambda: 54

    geometries = []
    toolbar.geometry = lambda spec: geometries.append(spec)

    mod.Toolbar._position_on_primary_monitor(toolbar)

    assert len(geometries) == 1
    x = int(geometries[0].split("+")[1])
    y = int(geometries[0].split("+")[2])
    assert (x, y) == (2727, 1254)
    assert x + 673 <= 3440
    assert y + 54 <= 1332
