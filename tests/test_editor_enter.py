"""編輯視窗的 Enter：只有編輯視窗是前景時才算「完成」，別處的 Enter 不能把它關掉（不需要顯示器）"""
import importlib.util
import os
import sys
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'lib'))
spec = importlib.util.spec_from_file_location(
    "截圖_editor_enter", os.path.join(os.path.dirname(__file__), '..', '工具列.py'))
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)

EDITOR_HWND = 0x2F06F8
TOOLBAR_HWND = 0x6E11C4


@pytest.fixture
def logs(monkeypatch):
    lines = []
    monkeypatch.setattr(mod, "log", lines.append)
    monkeypatch.setattr(mod.編輯畫面, "log", lines.append)  # 編輯畫面在 編輯畫面.py（拆檔第 5 批）
    return lines


def _editor(monkeypatch, foreground):
    monkeypatch.setattr(mod.編輯畫面, "user32", SimpleNamespace(GetForegroundWindow=lambda: foreground))
    ed = SimpleNamespace(wm_frame=lambda: hex(EDITOR_HWND), finish=Mock())
    ed._is_foreground = lambda: mod.Editor._is_foreground(ed)
    return ed


def test_enter_finishes_when_editor_is_foreground(monkeypatch, logs):
    ed = _editor(monkeypatch, EDITOR_HWND)
    assert mod.Editor._on_return_key(ed, SimpleNamespace(widget="canvas")) == "break"
    ed.finish.assert_called_once_with()
    assert logs == []


def test_enter_ignored_when_toolbar_is_foreground(monkeypatch, logs):
    """現場重現的情況：編輯視窗剛開、前景還在工具列，別處按的 Enter 不能按下「完成」"""
    ed = _editor(monkeypatch, TOOLBAR_HWND)
    assert mod.Editor._on_return_key(ed, SimpleNamespace(widget="canvas")) == "break"
    ed.finish.assert_not_called()
    assert len(logs) == 1 and "忽略 Enter" in logs[0]


def test_enter_ignored_when_foreground_check_fails(monkeypatch, logs):
    """讀不到前景視窗時寧可不完成，避免把截圖誤存掉"""
    def boom():
        raise OSError("user32 unavailable")
    monkeypatch.setattr(mod.編輯畫面, "user32", SimpleNamespace(GetForegroundWindow=boom))
    ed = SimpleNamespace(wm_frame=lambda: hex(EDITOR_HWND), finish=Mock())
    ed._is_foreground = lambda: mod.Editor._is_foreground(ed)
    mod.Editor._on_return_key(ed, SimpleNamespace(widget="canvas"))
    ed.finish.assert_not_called()


def test_foreground_compare_uses_full_pointer_size_handle(monkeypatch):
    """視窗代碼是指標大小：高位元不同就是不同視窗，不能只比低 32 位元（R3 GPT-6）"""
    big = 0x1_0000_1234
    monkeypatch.setattr(mod.編輯畫面, "user32", SimpleNamespace(GetForegroundWindow=lambda: big))
    assert mod.Editor._is_foreground(SimpleNamespace(wm_frame=lambda: hex(big))) is True
    assert mod.Editor._is_foreground(SimpleNamespace(wm_frame=lambda: hex(0x1234))) is False


def test_foreground_none_means_not_foreground(monkeypatch):
    """沒有前景視窗時 HWND 回傳 None，要當成「不是自己」"""
    monkeypatch.setattr(mod.編輯畫面, "user32", SimpleNamespace(GetForegroundWindow=lambda: None))
    assert mod.Editor._is_foreground(SimpleNamespace(wm_frame=lambda: hex(EDITOR_HWND))) is False


def test_user32_foreground_restype_is_hwnd():
    assert mod.ctypes.windll.user32.GetForegroundWindow.restype is mod.wintypes.HWND


# 工具列在 工具列.py、編輯畫面在 編輯畫面.py（拆檔第 5 批）：兩個一起看
SRC = "".join(open(os.path.join(os.path.dirname(__file__), '..', f), encoding="utf-8").read()
              for f in ('工具列.py', '編輯畫面.py'))


def test_editor_binds_return_to_guarded_handler():
    """Editor 的 <Return> 要接到有前景檢查的 _on_return_key，不能直接接 finish"""
    assert 'self.bind("<Return>", self._on_return_key)' in SRC
    assert 'self.bind("<Return>", lambda e: self.finish())' not in SRC


def _selector(start):
    from PIL import Image
    sel = SimpleNamespace(start=start, full=Image.new("RGB", (200, 100), "white"), finish=Mock(), vx=-1920, vy=0)
    sel.box = lambda e: mod.Selector.box(sel, e)
    return sel


def test_selector_release_goes_straight_to_editor():
    """放開滑鼠就截圖、直接進編輯視窗，不再有調整模式（董事長 2026-10-28）"""
    sel = _selector((10, 20))
    mod.Selector.release(sel, SimpleNamespace(x=60, y=70))
    img = sel.finish.call_args.args[0]
    assert img.size == (50, 50)
    assert sel.region == (10 - 1920, 20, 60 - 1920, 70)  # 範圍錄影用的虛擬桌面座標


def test_selector_release_clamps_drag_beyond_screen():
    sel = _selector((150, 50))
    mod.Selector.release(sel, SimpleNamespace(x=999, y=-40))
    assert sel.finish.call_args.args[0].size == (50, 50)


def test_selector_tiny_drag_cancels():
    sel = _selector((10, 10))
    mod.Selector.release(sel, SimpleNamespace(x=12, y=12))
    sel.finish.assert_called_once_with(None)


def test_selector_click_jitter_on_high_dpi_cancels():
    """225% 螢幕上點一下手抖 8 像素，不能開出 8×8 的編輯視窗（PR 審查 2026-10-30）"""
    sel = _selector((10, 10))
    mod.Selector.release(sel, SimpleNamespace(x=18, y=18))
    sel.finish.assert_called_once_with(None)


def test_ocr_capture_copies_text_without_any_window(monkeypatch):
    """截字：框好就辨識、直接放進剪貼簿，不開編輯視窗也不跳文字視窗（董事長 2026-10-30）"""
    copied = []
    monkeypatch.setattr(mod, "run_ocr_async", lambda widget, img, cb: cb("辨識出的字"))
    monkeypatch.setattr(mod, "TextWindow", lambda *a, **k: pytest.fail("截字不該跳文字視窗"))
    monkeypatch.setattr(mod, "Editor", lambda *a, **k: pytest.fail("截字不該開編輯視窗"))
    monkeypatch.setattr(mod.clipboard_win, "set_text", lambda t: copied.append(t) or True)
    labels = []
    tb = SimpleNamespace(attributes=Mock(), ocr_next=True, busy=True, ai_next=None, edit_next=False,
                         ocr_btn=SimpleNamespace(configure=lambda **kw: labels.append(kw["text"])),
                         flash=Mock())
    tb._copy_ocr_text = lambda text: mod.Toolbar._copy_ocr_text(tb, text)
    from PIL import Image
    mod.Toolbar.done(tb, Image.new("RGB", (40, 30), "white"))
    assert copied == ["辨識出的字"]
    assert labels == ["⏳ 辨識中…", "🔤 截字"]
    tb.flash.assert_called_once_with("✓ 已複製 5 字", tb.ocr_btn)
    assert tb.busy is False


@pytest.mark.parametrize("text, message", [
    ("", "✗ 沒辨識到文字"),
    ("   \n", "✗ 沒辨識到文字"),
    ("（文字辨識失敗：找不到語言套件）", "✗ 辨識失敗"),
])
def test_ocr_failure_flashes_and_keeps_clipboard(monkeypatch, text, message):
    """沒辨識到或失敗：不能把錯誤訊息或空字串蓋掉剪貼簿原本的內容"""
    monkeypatch.setattr(mod.clipboard_win, "set_text", lambda t: pytest.fail("不該動剪貼簿"))
    tb = SimpleNamespace(flash=Mock(), ocr_btn=object())
    mod.Toolbar._copy_ocr_text(tb, text)
    tb.flash.assert_called_once_with(message, tb.ocr_btn)


def test_ocr_busy_clipboard_is_reported(monkeypatch):
    monkeypatch.setattr(mod.clipboard_win, "set_text", lambda t: False)
    tb = SimpleNamespace(flash=Mock(), ocr_btn=object())
    mod.Toolbar._copy_ocr_text(tb, "文字")
    tb.flash.assert_called_once_with("✗ 剪貼簿忙碌，請再試", tb.ocr_btn)


def _done_toolbar(edit_next):
    return SimpleNamespace(attributes=Mock(), ocr_next=False, ai_next=None, edit_next=edit_next,
                           _finish_capture=Mock())


def test_screenshot_copies_directly_without_editor(monkeypatch):
    """✂ 截圖：框好就直接複製並存檔，不開編輯視窗（董事長 2026-10-30）"""
    from PIL import Image
    monkeypatch.setattr(mod, "Editor", lambda *a, **k: pytest.fail("直接截圖不該開編輯視窗"))
    tb = _done_toolbar(edit_next=False)
    img = Image.new("RGB", (40, 30), "white")
    mod.Toolbar.done(tb, img)
    tb._finish_capture.assert_called_once_with(img)


def test_menu_capture_with_edit_opens_editor_once(monkeypatch):
    """選單「截圖後編輯」才開編輯視窗；開完旗標歸零，下次截圖又是直接複製"""
    from PIL import Image
    opened = []
    monkeypatch.setattr(mod, "Editor", lambda master, img, cb: opened.append(img))
    tb = _done_toolbar(edit_next=True)
    img = Image.new("RGB", (40, 30), "white")
    mod.Toolbar.done(tb, img)
    assert opened == [img] and tb.edit_next is False
    tb._finish_capture.assert_not_called()


def test_capture_sets_edit_flag_only_when_asked():
    tb = SimpleNamespace(busy=False, hide_on_capture=SimpleNamespace(get=lambda: False), _open_selector=Mock())
    mod.Toolbar.capture(tb)
    assert tb.edit_next is False and tb.ocr_next is False
    tb.busy = False
    mod.Toolbar.capture(tb, edit=True)
    assert tb.edit_next is True
    assert 'label="✏ 截圖後編輯（畫筆、AI 改圖）", command=lambda: self.capture(edit=True)' in SRC  # 選單 12/02 加圖示
    assert "edit_after" not in SRC


def test_toolbar_has_separate_screenshot_and_text_buttons():
    assert 'text="🔤 截字"' in SRC
    assert 'self.ocr_btn.bind("<Button-1>", lambda e: self.capture(ocr=True))' in SRC
    assert 'self.btn.bind("<Button-1>", lambda e: self.capture())' in SRC


def test_toolbar_has_translate_and_explain_after_ocr():
    """翻譯、白話放在截字後面，框好直接送 AI（董事長 2026-10-30）"""
    # 工具列只留剪刀（董事長 2026-11-04），其他在框完後的工具排，處理中才出現
    assert mod.TOOLBAR_ROWS == [["btn"]]
    assert set(mod.STATUS_BUTTONS) == {"rec_btn", "ocr_btn", "trans_btn", "explain_btn"}
    assert "getattr(self, name).grid(row=r, column=col" in SRC
    assert 'self.capture_quick_ai("翻譯", self.trans_btn)' in SRC
    assert 'self.capture_quick_ai("白話解釋", self.explain_btn)' in SRC


@pytest.mark.parametrize("mode", ["翻譯", "白話解釋"])
def test_ai_buttons_use_their_own_mode_not_last_mode(mode):
    btn = object()
    tb = SimpleNamespace(busy=False, _last_ai_mode="找錯誤", quick_ai_btn=object(),
                         hide_on_capture=SimpleNamespace(get=lambda: False), _open_selector=Mock())
    mod.Toolbar.capture_quick_ai(tb, mode, btn)
    assert tb.ai_next == mode and tb.ai_btn is btn and tb.edit_next is False and tb.ocr_next is False
    tb.busy = False
    mod.Toolbar.capture_quick_ai(tb)  # ⚡ 照舊用上次的模式
    assert tb.ai_next == "找錯誤" and tb.ai_btn is tb.quick_ai_btn


@pytest.mark.parametrize("flags", [dict(ai_next="翻譯", ai_btn=object()), dict(ocr_next=True), dict(edit_next=True)])
def test_cancelled_capture_clears_all_flags(flags):
    """按 AI 鈕／截字／截圖後編輯，框選時按 Esc 取消：用途旗標要全清，下一次 ✂ 截圖不能被當成送 AI 或截字"""
    tb = SimpleNamespace(attributes=Mock(), ocr_next=False, ai_next=None, edit_next=False, ai_btn=None,
                         _finish_capture=Mock(), _run_quick_ai=Mock())
    vars(tb).update(flags)
    mod.Toolbar.done(tb, None)
    assert (tb.ocr_next, tb.ai_next, tb.edit_next, tb.ai_btn) == (False, None, False, None)
    tb._finish_capture.assert_called_once_with(None)
    tb._run_quick_ai.assert_not_called()


def test_done_passes_pressed_ai_button_and_clears_flags():
    from PIL import Image
    btn = object()
    tb = SimpleNamespace(attributes=Mock(), ocr_next=False, ai_next="翻譯", edit_next=False, ai_btn=btn,
                         _finish_capture=Mock(), _run_quick_ai=Mock())
    img = Image.new("RGB", (40, 30), "white")
    mod.Toolbar.done(tb, img)
    tb._run_quick_ai.assert_called_once_with(img, "翻譯", btn)
    assert tb.ai_next is None and tb.ai_btn is None


class _SyncThread:
    """把背景執行緒改成當場執行，測 AI 流程不用等"""
    def __init__(self, target, daemon):
        self.target = target

    def start(self):
        self.target()


@pytest.fixture
def quick_ai(monkeypatch):
    """回傳 (跑一次的函式, 文字視窗收到的內容, 對話視窗收到的內容)"""
    monkeypatch.setattr(mod, "image_to_ai_png", lambda img: b"png")
    monkeypatch.setattr(mod.claude_ai, "load_api_key", lambda: "k")
    monkeypatch.setattr(mod.threading, "Thread", _SyncThread)
    texts, chats = [], []
    monkeypatch.setattr(mod, "TextWindow", lambda master, text, failed=False: texts.append(text))
    monkeypatch.setattr(mod, "ChatWindow", lambda master, png, text: chats.append((png, text)))

    def run(mode, btn, quick_btn):
        tb = SimpleNamespace(quick_ai_btn=quick_btn, busy=True, _last_ai_mode="找錯誤", after=lambda ms, fn: fn())
        mod.Toolbar._run_quick_ai(tb, object(), mode, btn)
        return tb

    return run, texts, chats


def _recording_button(looks):
    # cget 故意回傳閃提示中的字：還原時不能拿它
    return SimpleNamespace(cget=lambda k: "✓ 已複製", configure=lambda **kw: looks.append(kw))


def test_ai_button_shows_progress_and_restores_fixed_label(monkeypatch, quick_ai):
    run, texts, chats = quick_ai
    monkeypatch.setattr(mod.claude_ai, "describe_image", lambda mode, png, key: "譯文")
    looks = []
    tb = run("翻譯", _recording_button(looks), object())
    assert [l["text"] for l in looks] == ["⏳ AI 處理中…", "🌐 翻譯"]
    assert texts == ["譯文"] and chats == [] and tb.busy is False and tb._last_ai_mode == "翻譯"


def test_explain_button_opens_chat_window(monkeypatch, quick_ai):
    run, texts, chats = quick_ai
    monkeypatch.setattr(mod.claude_ai, "describe_image", lambda mode, png, key: "白話說明")
    looks = []
    run("白話解釋", _recording_button(looks), object())
    assert chats == [(b"png", "白話說明")] and texts == []
    assert looks[-1]["text"] == "💬 白話"


def test_quick_ai_button_without_label_uses_green_look(monkeypatch, quick_ai):
    """⚡ 沒指定按鈕：處理中深綠 ⏳，完成回亮綠 ⚡"""
    run, texts, chats = quick_ai
    monkeypatch.setattr(mod.claude_ai, "describe_image", lambda mode, png, key: "結果")
    looks = []
    quick = SimpleNamespace(configure=lambda **kw: looks.append(kw))
    run("找錯誤", None, quick)
    assert looks == [{"bg": "#16a34a", "text": "⏳"}, {"bg": "#22c55e", "text": "⚡"}]


@pytest.mark.parametrize("boom, expect", [
    ("ai", "（AI 翻譯失敗："),
    ("png", "（AI 失敗：發生未預期的錯誤）"),
])
def test_quick_ai_errors_release_toolbar(monkeypatch, quick_ai, boom, expect):
    """AI 失敗或轉圖失敗：工具列一定要放開（busy=False）、按鈕字還原、用文字視窗顯示錯誤"""
    run, texts, chats = quick_ai
    if boom == "png":
        monkeypatch.setattr(mod, "image_to_ai_png", Mock(side_effect=MemoryError()))
    else:
        monkeypatch.setattr(mod.claude_ai, "describe_image",
                            Mock(side_effect=mod.claude_ai.AIError("連線逾時")))
    looks = []
    tb = run("翻譯", _recording_button(looks), object())
    assert tb.busy is False and looks[-1]["text"] == "🌐 翻譯"
    assert len(texts) == 1 and texts[0].startswith(expect) and chats == []


def test_explain_failure_before_image_ready_falls_back_to_text_window(monkeypatch, quick_ai):
    run, texts, chats = quick_ai
    monkeypatch.setattr(mod, "image_to_ai_png", Mock(side_effect=MemoryError()))
    run("白話解釋", _recording_button([]), object())
    assert chats == [] and len(texts) == 1


def test_ocr_text_starting_with_fullwidth_paren_is_copied(monkeypatch):
    """公文條列「（一）…」開頭是正常內容，不能被當成辨識失敗"""
    copied = []
    monkeypatch.setattr(mod.clipboard_win, "set_text", lambda t: copied.append(t) or True)
    tb = SimpleNamespace(flash=Mock(), ocr_btn=object())
    mod.Toolbar._copy_ocr_text(tb, "（一）本專案自即日起生效")
    assert copied == ["（一）本專案自即日起生效"]
    tb.flash.assert_called_once_with("✓ 已複製 12 字", tb.ocr_btn)


def test_hotkey_registration_failure_is_logged(logs):
    """快捷鍵被別的程式佔用：寫紀錄說是哪幾組，其他組照樣註冊"""
    calls = []

    def register(hwnd, hid, mods, vk):
        calls.append(hid)
        return hid != mod.HOTKEY_ID  # 只有 Ctrl+Shift+S 被佔用

    assert mod.register_hotkeys(register) == ["Ctrl+Shift+S 截圖"]
    assert calls == [mod.HOTKEY_ID, mod.HOTKEY_FULL_ID, mod.HOTKEY_REC_ID, mod.HOTKEY_RELOAD_ID]
    assert len(logs) == 1 and "Ctrl+Shift+S 截圖" in logs[0] and "註冊失敗" in logs[0]


def test_hotkey_registration_success_writes_no_log(logs):
    assert mod.register_hotkeys(lambda *a: 1) == []
    assert logs == []


def test_hotkey_registration_defaults_to_windows_api(monkeypatch, logs):
    """不帶參數時用 user32.RegisterHotKey（測試裡換成假的，不真的去搶快捷鍵）"""
    calls = []
    monkeypatch.setattr(mod.user32, "RegisterHotKey", lambda *a: calls.append(a) or 0)
    assert len(mod.register_hotkeys()) == 4 and len(calls) == 4
    assert "全螢幕" in logs[0]


def test_close_diagnostics_removed():
    """編輯視窗誤關已確認修好（10/29 實機），完成／取消不再每次寫診斷紀錄"""
    assert "_log_close" not in SRC and "traceback" not in SRC


def test_selector_has_no_adjust_mode_or_enter_confirm():
    assert "_draw_adjusting" not in SRC and "_on_confirm_key" not in SRC
    assert "<KeyRelease-Return>" not in SRC


def test_ai_entry_return_always_breaks():
    """AI 輸入欄按 Enter 只送 AI 指令，一定擋住事件，不能再觸發編輯視窗的「完成」"""
    probe = SimpleNamespace(_ai_edit=Mock(return_value="任何回傳值"), _is_foreground=lambda: True)
    assert mod.Editor._on_ai_return(probe, SimpleNamespace()) == "break"
    probe._ai_edit.assert_called_once_with()
    assert 'self._ai_entry.bind("<Return>", self._on_ai_return)' in SRC


def test_ai_entry_return_ignored_when_not_foreground():
    """別處的 Enter 不能替使用者送出 AI 指令（R3 GPT-6）"""
    probe = SimpleNamespace(_ai_edit=Mock(), _is_foreground=lambda: False)
    assert mod.Editor._on_ai_return(probe, SimpleNamespace()) == "break"
    probe._ai_edit.assert_not_called()


@pytest.mark.parametrize("foreground", [True, False])
def test_key_guard_only_runs_handler_when_foreground(monkeypatch, logs, foreground):
    """Esc、Delete、Ctrl+Z 等按鍵：不是前景就不動作，免得別處按 Esc 把整張截圖取消掉（R3 GPT-6）"""
    handler = Mock(return_value="結果")
    ed = SimpleNamespace(_is_foreground=lambda: foreground)
    run = mod.Editor._key_guard(ed, handler)
    result = run(SimpleNamespace(keysym="Escape"))
    if foreground:
        handler.assert_called_once()
        assert result == "結果"
    else:
        handler.assert_not_called()
        assert result == "break" and "忽略按鍵 Escape" in logs[0]


def test_destructive_keys_are_guarded_in_editor():
    # Esc 在輸入欄也要處理（取消打到一半的字）；其他鍵在輸入欄交給輸入欄（踩坑 35）
    for key, target in [("<Escape>", "self._on_escape, in_input=True"), ("<Delete>", "self._delete_selected"),
                        ("<BackSpace>", "self._delete_selected"), ("<Control-z>", "lambda e: self.undo()")]:
        assert f'self.bind("{key}", self._key_guard({target}))' in SRC, key


def test_bring_to_foreground_calls_set_foreground_window(monkeypatch):
    """編輯視窗開好就成為 Windows 前景，使用者不必先點一下才能按 Enter（R3 Gemini）"""
    calls = []
    monkeypatch.setattr(mod.編輯畫面, "user32", SimpleNamespace(SetForegroundWindow=calls.append))
    mod.Editor._bring_to_foreground(SimpleNamespace(wm_frame=lambda: hex(EDITOR_HWND)))
    assert calls == [EDITOR_HWND]
    assert "self.focus_force()\n        self._bring_to_foreground()" in SRC


def test_bring_to_foreground_failure_is_silent(monkeypatch):
    def boom(h):
        raise OSError("denied")
    monkeypatch.setattr(mod.編輯畫面, "user32", SimpleNamespace(SetForegroundWindow=boom))
    mod.Editor._bring_to_foreground(SimpleNamespace(wm_frame=lambda: hex(EDITOR_HWND)))
