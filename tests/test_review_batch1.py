"""整套審查第一批（2026-12-13，踩坑 80～84）：複製改錯字、編輯畫面復原、快捷鍵、卡住的忙碌狀態、錄影收尾。"""
import importlib.util
import os
import queue
import subprocess
import sys
import threading
import time
import tkinter as tk
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from PIL import Image

HERE = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..')
sys.path[:0] = [HERE, os.path.join(HERE, 'lib')]


def _load(name, file):
    spec = importlib.util.spec_from_file_location(name, os.path.join(HERE, file),
                                                  loader=importlib.machinery.SourceFileLoader(name, os.path.join(HERE, file)))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


mod = _load("截圖_review1", "工具列.py")
text = _load("文字修正_review1", "文字修正.pyw")
import 字幕工具  # noqa: E402
import 編輯畫面  # noqa: E402
import 錄影  # noqa: E402

Editor = 編輯畫面.Editor


# --- 踩坑 80：複製時不能拆壞旁邊的常用詞 ---

WORDS = {"所以": 9000, "可以": 9000, "專案": 900, "經過": 900, "已經": 9000, "完成": 900, "經營": 900}
RULES = {"以經": "已經", "以完成": "已完成", "案完成": "按完成"}


def _copy(sentence, words=WORDS):
    return text.apply_all(sentence, text.find_corrections(sentence, RULES, words))


@pytest.mark.parametrize("sentence", ["所以經過討論", "可以經營", "可以完成", "專案完成"])
def test_copy_keeps_correct_sentences(sentence):
    assert _copy(sentence) == sentence


def test_copy_still_fixes_real_typos():
    assert _copy("我以經好了，所以經過討論") == "我已經好了，所以經過討論"


def test_watcher_passes_word_list():
    """只改 find_corrections 不夠，真正在跑的監看也要把詞表傳進去"""
    seq, written = [1], []
    w = text.ClipboardWatcher(lambda: RULES, lambda *a: w.stop(), Mock(), get_seq=lambda: seq[0], get_words=lambda: WORDS)
    w._read_clipboard = lambda: "我以經好了，所以經過討論"
    w._write_clipboard = lambda t: written.append(t) or True
    w.start()
    seq[0] = 2
    w._thread.join(5)
    w.stop()
    assert written == ["我已經好了，所以經過討論"]


def test_toolbar_watcher_uses_typing_word_list():
    src = open(os.path.join(HERE, "文字修正.pyw"), encoding="utf-8").read()
    assert "get_words=lambda: self._typing.words.get()" in src
    assert src.index("self._typing = 打字監看") < src.index("self._watcher.start()  #"), "詞表還沒建好就開始監看，第一次複製會出錯"


# --- 踩坑 81、84：編輯畫面 ---

GRAY = {"kind": "saturation", "factor": 0.0}


def box(n):
    return {"kind": "rect", "box": (n, n, n + 20, n + 20), "color": "#FF3B30", "width": 3}


def left(ed):
    return [op["box"][0] for op in ed.ops]


@pytest.fixture
def ed(monkeypatch):
    monkeypatch.setattr(編輯畫面, "dark_title_bar_soon", lambda w: None)
    e = Editor.__new__(Editor)
    e.__dict__.update(base=Image.new("RGB", (200, 200), "white"), ops=[], _undo_stack=[], selected_idx=None, s=1.0,
                      tool="select", color="#FF3B30", width=3, cur=None, temp=None, _text_entry=None, _sel_drag_last=None,
                      _sel_resize_handle=None, _sel_changed=False, redraw=lambda: None, _refit_canvas=lambda: None,
                      canvas=SimpleNamespace(focus_set=lambda: None), title=lambda *a: None, after=lambda *a: None,
                      _ai_entry=SimpleNamespace(delete=lambda *a: None))
    return e


def at(x, y):
    return SimpleNamespace(x=x, y=y)


def test_undo_after_delete_brings_back_box_then_brightness(ed):
    """畫兩個、調亮、刪一個：第一次復原救回刪掉的，第二次復原調亮"""
    ed.ops = [box(10), box(60)]
    white = ed.base
    ed._apply_actions([GRAY], "本機")
    assert ed.base is not white
    ed.selected_idx = 0
    ed._delete_selected()
    assert left(ed) == [60]
    ed.undo()
    assert left(ed) == [10, 60] and ed.base is not white
    ed.undo()
    assert left(ed) == [10, 60] and ed.base is white


def test_undo_only_removes_last_drawn_even_when_counts_match(ed):
    """刪掉舊的兩個、再畫兩個新的：復原只拿掉最後畫的那個"""
    ed.ops = [box(10), box(60)]
    ed._apply_actions([GRAY], "本機")
    for _ in range(2):
        ed.selected_idx = 0
        ed._delete_selected()
    ed.tool = "rect"
    for x in (100, 150):
        ed.press(at(x, x))
        ed.release(at(x + 20, x + 20))
    ed.undo()
    assert left(ed) == [100]


def test_drag_is_one_undo_step_and_click_is_none(ed):
    ed.ops = [box(10)]
    ed.press(at(20, 10))
    ed.release(at(20, 10))
    assert ed._undo_stack == []  # 只是點選，沒有改東西
    ed.press(at(20, 10))
    for x in (30, 40, 50):
        ed.drag(at(x, 10))
    ed.release(at(50, 10))
    assert left(ed) == [40] and len(ed._undo_stack) == 1
    ed.undo()
    assert left(ed) == [10]


def test_undo_history_is_bounded(ed):
    """4K 底圖一張約 24 MB：底圖最多留幾張，步數也有上限"""
    for _ in range(編輯畫面.UNDO_BASES + 5):
        ed._apply_actions([GRAY], "本機")
    assert len({id(b) for b, _ in ed._undo_stack}) <= 編輯畫面.UNDO_BASES
    for _ in range(編輯畫面.UNDO_MAX + 20):
        ed._remember()
    assert len(ed._undo_stack) == 編輯畫面.UNDO_MAX


def test_enter_in_text_box_is_newline_not_finish(ed):
    ed._is_foreground = lambda: True
    ed.finish = Mock()
    entry = tk.Text.__new__(tk.Text)
    assert ed._on_return_key(SimpleNamespace(widget=entry)) is None
    ed.finish.assert_not_called()
    ed._on_return_key(SimpleNamespace(widget="畫布"))
    ed.finish.assert_called_once_with()


def test_text_box_grows_with_lines():
    root = tk.Tk()
    root.withdraw()
    try:
        entry = tk.Text(root, height=1)
        entry.bind("<<Modified>>", lambda e: Editor._fit_text_height(entry))
        heights = []
        for piece in ("一", "\n二", "\n三", "\n" * 20):
            entry.insert("end", piece)
            root.update()
            heights.append(entry.cget("height"))
        entry.delete("2.0", "end")
        root.update()
        assert heights == [1, 2, 3, 8] and entry.cget("height") < 3
    finally:
        root.destroy()


@pytest.mark.parametrize("bad", ["沒這個資料夾/圖.png", "圖.pn"])
def test_save_as_failure_is_told(ed, monkeypatch, tmp_path, bad):
    shown, titles = Mock(), []
    ed._commit_text = lambda: None
    ed.title = titles.append
    monkeypatch.setattr(編輯畫面, "SAVE_DIR", str(tmp_path))
    monkeypatch.setattr(編輯畫面, "log", lambda t: None)
    monkeypatch.setattr(編輯畫面.messagebox, "showerror", shown)
    monkeypatch.setattr(編輯畫面.filedialog, "asksaveasfilename", lambda **k: str(tmp_path / bad))
    ed.save_as()
    assert shown.call_count == 1 and "沒有存起來" in shown.call_args.kwargs["message"]
    assert titles == []


def test_close_drops_images(ed):
    ed.destroy = lambda: None
    ed.on_done = Mock()
    ed._remember()
    ed.cancel()
    assert ed.base is None and ed._undo_stack == []
    ed.on_done.assert_called_once_with(None)


# --- 踩坑 82：背景執行緒不碰 Tk ---

def test_hotkey_before_mainloop_survives_and_is_delivered(monkeypatch):
    """還沒進主迴圈就按快捷鍵：執行緒不能死，進主迴圈後那一下照做，後面的也還會動"""
    root = tk.Tk()
    root.withdraw()
    try:
        messages = queue.Queue()

        def get_message(ref, *a):
            kind = messages.get()
            ref._obj.message, ref._obj.wParam = 0x0312, kind or 0
            return 0 if kind is None else 1
        monkeypatch.setattr(mod, "register_hotkeys", lambda: None)
        monkeypatch.setattr(mod, "user32", SimpleNamespace(GetMessageW=get_message))
        root.event_queue = queue.Queue()
        root._poll_events = lambda: mod.Toolbar._poll_events(root)
        got = []
        root.bind("<<Hotkey>>", lambda e: got.append("截圖"))
        root.bind("<<HotkeyFull>>", lambda e: (got.append("全螢幕"), root.quit()))
        loop = threading.Thread(target=mod.Toolbar._hotkey_loop, args=(root,), daemon=True)
        loop.start()
        messages.put(mod.HOTKEY_ID)
        time.sleep(1.5)  # Tk 會先等主迴圈 1 秒才丟例外，等不夠久抓不到
        assert loop.is_alive()
        root.after(50, root._poll_events)  # 跟 _start_background_work 一樣，進主迴圈後才開始拿
        root.after(400, messages.put, mod.HOTKEY_FULL_ID)
        root.after(5000, root.quit)
        root.mainloop()
        assert got == ["截圖", "全螢幕"]
        messages.put(None)
        loop.join(2)
        assert not loop.is_alive()
    finally:
        root.destroy()


def test_tray_click_never_waits_for_main_thread(monkeypatch):
    """關閉時主執行緒在等系統匣執行緒：點圖示不能反過來等主執行緒"""
    made = {}

    class FakeTray:
        def __init__(self, forward):
            made["forward"] = forward

        def start(self):
            return True
    monkeypatch.setattr(mod, "TrayIcon", FakeTray)
    tb = SimpleNamespace(bind=Mock(), _on_tray=Mock(), event_queue=queue.Queue(), event_generate=Mock())
    mod.Toolbar._start_tray(tb)
    made["forward"]("capture")
    tb.event_generate.assert_not_called()
    assert tb.event_queue.get_nowait() == "<<Tray>>" and tb.tray_queue.get_nowait() == "capture"


# --- 踩坑 83：忙碌狀態一定會放下 ---

def test_reload_query_error_still_answers(monkeypatch):
    def boom(name):
        raise subprocess.TimeoutExpired("powershell", 30)
    monkeypatch.setattr(mod, "app_running", boom)
    monkeypatch.setattr(mod, "log", lambda t: None)
    tb = SimpleNamespace(reload_queue=queue.Queue(), reload_busy=True, arrow=Mock(), flash=Mock(), btn=None)
    mod.Toolbar._find_running_worker(tb, ("Claude",))
    mod.Toolbar._reload_poll(tb)
    assert tb.reload_busy is False
    tb.arrow.configure.assert_called_with(text="▾")


def test_powershell_has_timeout(monkeypatch):
    run = Mock(return_value=SimpleNamespace(stdout="True\n"))
    monkeypatch.setattr(mod.subprocess, "run", run)
    assert mod._ps("x") == "True" and run.call_args.kwargs["timeout"] > 0


def test_stuck_mux_saves_silent_video(monkeypatch, tmp_path):
    monkeypatch.setattr(錄影, "log", lambda t: None)
    video, audio, out = tmp_path / "v.mp4", tmp_path / "a.raw", tmp_path / "出.mp4"
    video.write_bytes(b"v" * 5000)
    audio.write_bytes(b"a" * 5000)

    def run(args, timeout=None, **kw):
        assert timeout
        out.write_bytes(b"half")  # 卡住前已經寫了一半
        raise subprocess.TimeoutExpired(args, timeout)
    assert 錄影.finish_recording("ffmpeg", str(video), str(audio), ("f32le", 48000, 2), 0, str(out), False, run) == str(out)
    assert out.read_bytes() == b"v" * 5000


def test_mux_timeout_grows_with_length(tmp_path):
    """一小時錄影的聲音約 1.4 GB，不能用短短的固定時限誤殺"""
    f = tmp_path / "x"
    with open(f, "wb") as h:
        h.truncate(1_400_000_000)
    assert 錄影.mux_timeout(str(f)) > 600


def _recorder(tmp_path, proc, size):
    r = 錄影.RegionRecorder(run=Mock(return_value=SimpleNamespace(returncode=1, stderr=b"")))
    r._tmp_video, r._tmp_audio, r._tmp_log, r._tmp_note = (str(tmp_path / n) for n in "valn")
    with open(r._tmp_video, "wb") as f:
        f.write(b"v" * size)
    r.path, r.proc, r._video_started = str(tmp_path / "影片" / "出.mp4"), proc, 0
    r.audio = SimpleNamespace(stop=Mock(), error=None, format=None, started_at=None)
    return r


def test_killed_ffmpeg_is_waited_for(monkeypatch, tmp_path):
    monkeypatch.setattr(錄影, "log", lambda t: None)
    order = []
    proc = SimpleNamespace(communicate=Mock(side_effect=subprocess.TimeoutExpired("ffmpeg", 60)),
                           kill=lambda: order.append("砍"), wait=lambda timeout: order.append("等結束"))
    r = _recorder(tmp_path, proc, 5000)
    monkeypatch.setattr(錄影, "finish_recording", lambda *a: order.append("搬檔"))
    r.stop()
    assert order == ["砍", "等結束", "搬檔"]


def test_kill_error_still_stops_audio_and_job(monkeypatch, tmp_path):
    monkeypatch.setattr(錄影, "log", lambda t: None)
    released = []
    monkeypatch.setattr(錄影.process_win, "release_job", released.append)
    proc = SimpleNamespace(communicate=Mock(side_effect=OSError("管道斷了")), kill=Mock(side_effect=OSError("拒絕存取")))
    r = _recorder(tmp_path, proc, 5000)
    r._job, audio = 77, r.audio
    r.stop()
    audio.stop.assert_called_once_with()
    assert released == [77]


def test_header_only_video_is_not_saved(monkeypatch, tmp_path):
    """只有 28 位元組檔頭＝沒錄到畫面，不能說已存影片"""
    monkeypatch.setattr(錄影, "log", lambda t: None)
    r = _recorder(tmp_path, SimpleNamespace(communicate=Mock()), 28)
    assert r.stop() is None
    assert not os.path.exists(r.path)


def test_subtitle_burn_has_timeout_and_removes_half_file(tmp_path):
    srt, out = tmp_path / "a.srt", tmp_path / "出.mp4"
    srt.write_text("x", encoding="utf-8")
    calls = []

    def run(cmd, timeout=None, **kw):
        calls.append(timeout)
        out.write_bytes(b"half")
        raise subprocess.TimeoutExpired(cmd, timeout)
    with pytest.raises(RuntimeError):
        字幕工具.燒字幕("ffmpeg", "影片.mp4", str(srt), str(out), run=run)
    assert calls == [字幕工具.燒字幕時限] and 字幕工具.燒字幕時限 < 錄影.SUBTITLE_TIMEOUT
    assert not out.exists()
