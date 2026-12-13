"""錄完自動加中文字幕（董事長 2026-11-02）：不呼叫真的語音辨識，也不開視窗"""
import importlib.util
import json
import os
import queue
import subprocess
import sys
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

ROOT = os.path.join(os.path.dirname(__file__), '..')
sys.path.insert(0, os.path.join(ROOT, 'lib'))
spec = importlib.util.spec_from_file_location("截圖_subtitles", os.path.join(ROOT, '工具列.py'))
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)
spec2 = importlib.util.spec_from_file_location("字幕工具_測試", os.path.join(ROOT, '字幕工具.py'))
sub = importlib.util.module_from_spec(spec2)
spec2.loader.exec_module(sub)


@pytest.mark.parametrize("before,after", [
    ("这里是头发和后面的软件", "這裡是頭髮和後面的軟體"),
    ("于是发现很干净", "於是發現很乾淨"),
    ("今天我們來看這裡的頭髮", "今天我們來看這裡的頭髮"),  # 已經是繁體不能改壞
    ("台灣的公里數", "台灣的公里數"),  # 「臺」不要出現；公里的里不能變成裡
    ("好,我們看1,000元", "好，我們看1,000元"),
])
def test_traditional_chinese(before, after):
    assert sub.轉繁體(before) == after


def test_long_sentence_splits_at_punctuation_and_keeps_time():
    parts = sub.切段("第一句話講完了，第二句話也講完了，第三句", 10.0, 20.0, 10)
    assert all(len(t) <= 10 for _, _, t in parts)
    assert parts[0][2] == "第一句話講完了，"
    assert parts[0][0] == 10.0 and abs(parts[-1][1] - 20.0) < 1e-6
    assert all(parts[i][1] == parts[i + 1][0] for i in range(len(parts) - 1))


def test_long_sentence_without_punctuation_is_still_cut():
    parts = sub.切段("一" * 25, 0, 5, 10)
    assert [len(t) for _, _, t in parts] == [10, 10, 5]


def test_chars_per_line_follow_shape_of_region():
    assert sub.每行字數(1920, 1080) == 28
    assert sub.每行字數(400, 800) == 8  # 直長的小範圍
    assert sub.每行字數(3440, 400) == 40  # 上限：一行太長難讀


def test_srt_format():
    text = sub.組SRT([(0.0, 1.5, "第一句"), (3661.25, 3662.0, "第二句")])
    assert text == "1\n00:00:00,000 --> 00:00:01,500\n第一句\n\n2\n01:01:01,250 --> 01:01:02,000\n第二句\n\n"


@pytest.mark.parametrize("text,bad", [("字幕由Amara社區提供", True), ("請不吝點贊訂閱", True), ("今天講錄影功能", False)])
def test_hallucinated_lines_are_dropped(text, bad):
    assert sub.是幻覺(text) is bad


def test_burn_tries_nvenc_then_cpu_and_uses_plain_name(tmp_path):
    """筆電沒有 NVIDIA 顯卡要退回一般編碼；字幕濾鏡只拿到簡單檔名，路徑裡的中文、空白才不會出事"""
    srt = tmp_path / "範圍 錄影.srt"
    srt.write_text("x", encoding="utf-8")
    calls = []

    def run(cmd, **kw):
        calls.append((cmd, kw))
        assert os.path.isfile(os.path.join(kw["cwd"], "sub.srt"))
        return SimpleNamespace(returncode=1 if "h264_nvenc" in cmd else 0, stderr=b"")

    sub.燒字幕("ffmpeg.exe", "影片.mp4", str(srt), str(tmp_path / "出.mp4"), run=run)
    assert ["h264_nvenc" in c for c, _ in calls] == [True, False]
    assert all(kw["creationflags"] == subprocess.CREATE_NO_WINDOW for _, kw in calls)
    assert calls[0][0][calls[0][0].index("-vf") + 1].startswith("subtitles=sub.srt:")
    assert "-c:a" in calls[0][0] and calls[0][0][calls[0][0].index("-c:a") + 1] == "copy"


def test_burn_failure_raises_and_leaves_no_half_file(tmp_path):
    srt = tmp_path / "a.srt"
    srt.write_text("x", encoding="utf-8")
    out = tmp_path / "出.mp4"

    def run(cmd, **kw):
        out.write_bytes(b"half")
        return SimpleNamespace(returncode=1, stderr=b"boom")

    with pytest.raises(RuntimeError):
        sub.燒字幕("ffmpeg.exe", "影片.mp4", str(srt), str(out), run=run)
    assert not out.exists()


def test_video_size_parsed_from_ffmpeg():
    err = "Stream #0:0: Video: h264 (High) (avc1 / 0x31637661), yuv420p, 1280x720 [SAR 1:1], 30 fps"
    assert sub.影片大小("ffmpeg", "a.mp4", run=lambda *a, **k: SimpleNamespace(stderr=err)) == (1280, 720)
    assert sub.影片大小("ffmpeg", "a.mp4", run=lambda *a, **k: SimpleNamespace(stderr="")) == (1920, 1080)


def test_tool_prints_no_speech_without_making_files(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(sub, "影片大小", lambda *a: (1280, 720))
    monkeypatch.setattr(sub, "有聲音", lambda *a: True)
    monkeypatch.setattr(sub, "辨識", lambda *a: ([], "en"))
    video = tmp_path / "a.mp4"
    assert sub.主程式([str(video), "--ffmpeg", "f", "--模型", "m"]) == 0
    assert json.loads(capsys.readouterr().out)["狀態"] == "沒有語音"
    assert list(tmp_path.iterdir()) == []


def test_tool_keeps_original_video_and_reports_outputs(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(sub, "影片大小", lambda *a: (1280, 720))
    monkeypatch.setattr(sub, "有聲音", lambda *a: True)
    monkeypatch.setattr(sub, "辨識", lambda *a: ([(0, 1, "你好")], "zh"))
    monkeypatch.setattr(sub, "燒字幕", lambda f, v, s, o: open(o, "wb").close())
    video = tmp_path / "錄影 1.mp4"
    video.write_bytes(b"original")
    assert sub.主程式([str(video), "--ffmpeg", "f", "--模型", "m"]) == 0
    info = json.loads(capsys.readouterr().out)
    assert info["狀態"] == "完成" and info["條數"] == 1
    assert video.read_bytes() == b"original"
    assert info["影片"].endswith("錄影 1_字幕.mp4") and os.path.isfile(info["影片"])
    assert open(info["字幕檔"], "rb").read().startswith(b"\xef\xbb\xbf")  # 有 BOM，播放器才不會亂碼


def test_tool_reports_failure_as_json(tmp_path, monkeypatch, capsys):
    def boom(*a):
        raise OSError("壞了")
    monkeypatch.setattr(sub, "影片大小", boom)
    assert sub.主程式(["a.mp4", "--ffmpeg", "f", "--模型", "m"]) == 1
    assert json.loads(capsys.readouterr().out)["狀態"] == "失敗"


@pytest.mark.parametrize("code,out,expected", [
    (0, '進度\n{"狀態": "完成", "語言": "zh"}', "✓ 中文字幕好了"),
    (0, '{"狀態": "完成", "語言": "en"}', "✓ 字幕好了（en，未翻譯）"),
    (0, '{"狀態": "沒有語音", "語言": "en"}', "這支影片沒聽到人聲"),
    (1, '{"狀態": "失敗", "錯誤": "x"}', "✗ 字幕失敗"),
    (1, "", "✗ 字幕失敗"),
])
def test_toolbar_message(monkeypatch, code, out, expected):
    monkeypatch.setattr(mod.錄影, "log", lambda t: None)
    assert mod.錄影.subtitle_message(code, out) == expected


def test_make_subtitles_runs_hidden_and_low_priority(monkeypatch, tmp_path):
    monkeypatch.setattr(mod.錄影, "SUBTITLE_PYTHON", __file__)
    monkeypatch.setattr(mod.錄影, "SUBTITLE_MODELS", str(tmp_path))
    seen = {}

    def run(cmd, **kw):
        seen.update(cmd=cmd, **kw)
        return SimpleNamespace(returncode=0, stdout='{"狀態": "完成", "語言": "zh"}')

    assert mod.make_subtitles("影片.mp4", "ffmpeg.exe", run=run) == "✓ 中文字幕好了"
    assert seen["creationflags"] & subprocess.CREATE_NO_WINDOW
    assert seen["creationflags"] & subprocess.BELOW_NORMAL_PRIORITY_CLASS
    assert mod.錄影.SUBTITLE_SCRIPT in seen["cmd"] and "影片.mp4" in seen["cmd"]


def test_make_subtitles_without_tool_keeps_going(monkeypatch):
    """筆電沒裝語音辨識：影片照存，只提示沒字幕"""
    monkeypatch.setattr(mod.錄影, "SUBTITLE_PYTHON", r"Z:\沒有這支\python.exe")
    monkeypatch.setattr(mod.錄影, "log", lambda t: None)
    run = Mock()
    assert mod.make_subtitles("影片.mp4", "ffmpeg.exe", run=run) == "這台電腦沒裝字幕工具"
    run.assert_not_called()


def test_make_subtitles_process_error_is_reported(monkeypatch, tmp_path):
    monkeypatch.setattr(mod.錄影, "SUBTITLE_PYTHON", __file__)
    monkeypatch.setattr(mod.錄影, "SUBTITLE_MODELS", str(tmp_path))
    monkeypatch.setattr(mod.錄影, "log", lambda t: None)

    def run(*a, **k):
        raise subprocess.TimeoutExpired("python", 1)

    assert mod.make_subtitles("影片.mp4", "ffmpeg.exe", run=run) == "✗ 字幕失敗"
    assert not mod.錄影.subtitle_lock.locked()


def _rec_toolbar(auto, monkeypatch):
    tb = SimpleNamespace(rec_queue=queue.Queue(), subtitle_queue=queue.Queue(), rec_btn=Mock(), flash=Mock(),
                         auto_subtitle=SimpleNamespace(get=lambda: auto), rec_since=1.0, rec_busy=True,
                         after=Mock(), _subtitle_worker=Mock(), _rec_tick=Mock(), FG="#e6e6e6", _flashing={},
                         _check_stopped=Mock())
    tb._rec_tick_once = lambda: mod.Toolbar._rec_tick_once(tb)
    tb._sync_status_buttons = Mock()
    started = []

    class FakeThread:
        def __init__(self, target, args=(), daemon=None, name=None):
            started.append((target, args))

        def start(self):
            pass

    monkeypatch.setattr(mod.threading, "Thread", FakeThread)
    return tb, started


def test_saved_video_starts_subtitles(monkeypatch):
    tb, started = _rec_toolbar(True, monkeypatch)
    tb.rec_queue.put(("stopped", "影片.mp4", None))
    mod.Toolbar._rec_tick(tb)
    assert started == [(tb._subtitle_worker, ("影片.mp4",))]
    tb.flash.assert_called_once_with("✓ 已存影片", tb.rec_btn)


@pytest.mark.parametrize("auto,path", [(False, "影片.mp4"), (True, None)])
def test_no_subtitles_when_turned_off_or_save_failed(monkeypatch, auto, path):
    tb, started = _rec_toolbar(auto, monkeypatch)
    tb.rec_queue.put(("stopped", path, None))
    mod.Toolbar._rec_tick(tb)
    assert started == []


def test_subtitle_done_does_not_disturb_new_recording(monkeypatch):
    """字幕做好時可能已經在錄下一支：只閃提示，不能動錄影狀態"""
    tb, _ = _rec_toolbar(True, monkeypatch)
    tb.rec_busy = True
    tb.subtitle_queue.put("✓ 中文字幕好了")
    mod.Toolbar._rec_tick(tb)
    tb.flash.assert_called_once_with("✓ 中文字幕好了", tb.rec_btn)
    assert tb.rec_since == 1.0 and tb.rec_busy is True


def test_worker_never_crashes(monkeypatch):
    tb = SimpleNamespace(subtitle_queue=queue.Queue())
    monkeypatch.setattr(mod, "log", lambda t: None)

    def boom(v):
        raise ValueError("x")
    monkeypatch.setattr(mod, "make_subtitles", boom)
    mod.Toolbar._subtitle_worker(tb, "影片.mp4")
    assert tb.subtitle_queue.get_nowait() == "✗ 字幕失敗"


def test_menu_can_turn_it_off():
    src = open(os.path.join(ROOT, '工具列.py'), encoding="utf-8").read()
    assert 'label="錄完自動加中文字幕", variable=self.auto_subtitle' in src
    assert "self.auto_subtitle = tk.BooleanVar(value=True)" in src
