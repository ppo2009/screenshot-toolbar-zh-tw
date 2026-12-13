"""錄影的故障測試：不管哪裡出錯，已經錄到的影片都不能不見（董事長 2026-11-04 查 BUG）"""
import importlib.util
import json
import os
import subprocess
import sys
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

HERE = os.path.join(os.path.dirname(__file__), '..')
sys.path.insert(0, os.path.join(HERE, 'lib'))
spec = importlib.util.spec_from_file_location("截圖_record_fail", os.path.join(HERE, '工具列.py'))
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)


class Proc:
    def __init__(self, args, writes=True, hang=False):
        self.args, self.writes, self.hang = args, writes, hang
        self.returncode = None
        self.killed = False

    def wait(self, timeout=None):
        raise subprocess.TimeoutExpired("ffmpeg", timeout)

    def poll(self):
        return self.returncode

    def communicate(self, data=None, timeout=None):
        if self.writes:
            with open(self.args[-1], "wb") as f:
                f.write(b"video" * 400)  # 1024 位元組以下會被當成沒錄到畫面
        if self.hang:
            raise subprocess.TimeoutExpired("ffmpeg", timeout)
        self.returncode = 0
        return b"", b""

    def kill(self):
        self.killed = True
        self.returncode = -9


class Audio:
    error = None

    def __init__(self):
        self.format, self.started_at = None, None

    def start(self, path):
        with open(path, "wb") as f:
            f.write(b"\0" * 64)
        self.format, self.started_at = ("f32le", 48000, 2), 100.0

    def stop(self):
        pass


@pytest.fixture
def env(monkeypatch, tmp_path):
    temp, videos = tmp_path / "tmp", tmp_path / "Videos"
    temp.mkdir()
    logs = []
    monkeypatch.setattr(mod.錄影, "find_ffmpeg", lambda: "ffmpeg.exe")  # 錄影的程式在 錄影.py（拆檔第 2 批）
    monkeypatch.setattr(mod.錄影, "VIDEO_DIR", str(videos))
    monkeypatch.setattr(mod.錄影.tempfile, "gettempdir", lambda: str(temp))
    monkeypatch.setattr(mod, "log", logs.append)
    monkeypatch.setattr(mod.錄影, "log", logs.append)
    return SimpleNamespace(temp=temp, videos=videos, logs=logs)


def run_ok(args, **kw):
    if "-list_devices" in args:
        return SimpleNamespace(stderr=b"", returncode=0)
    with open(args[-1], "wb") as f:
        f.write(b"video+audio")
    return SimpleNamespace(returncode=0, stderr=b"")


def run_fail(args, **kw):
    if "-list_devices" in args:
        return SimpleNamespace(stderr=b"", returncode=0)
    return SimpleNamespace(returncode=1, stderr=b"bad")


def recorder(popen=None, run=run_ok, audio=Audio):
    return mod.RegionRecorder(popen or (lambda a, **k: Proc(a)), audio_factory=audio, run=run)


def temp_names(env):
    return sorted(p.name for p in env.temp.iterdir())


def test_cannot_save_keeps_temp_video_for_next_time(env, monkeypatch):
    """合成失敗、搬檔也失敗（硬碟滿、權限）：舊版會連暫存檔一起刪掉，整支影片就沒了"""
    r = recorder(run=run_fail)
    r.start((0, 0, 100, 100))
    monkeypatch.setattr(mod.錄影.shutil, "move", Mock(side_effect=OSError("硬碟滿了")))
    assert r.stop() is None
    names = temp_names(env)
    assert any(n.endswith(".mp4") for n in names) and any(n.endswith(".json") for n in names)
    assert any("暫存檔留著" in line for line in env.logs)


def test_kept_temp_is_recovered_next_start(env, monkeypatch):
    r = recorder(run=run_fail)
    path = r.start((0, 0, 100, 100))
    real_move = mod.錄影.shutil.move
    monkeypatch.setattr(mod.錄影.shutil, "move", Mock(side_effect=OSError("硬碟滿了")))
    r.stop()
    monkeypatch.setattr(mod.錄影.shutil, "move", real_move)
    with open(r._tmp_video, "wb") as f:  # 假影片要大過「只有檔頭」的門檻
        f.write(b"video" * 400)
    stamps = mod.leftover_recordings()
    assert len(stamps) == 1
    assert mod.recover_recording(stamps[0], run=run_ok) == path
    assert open(path, "rb").read() == b"video+audio"
    assert temp_names(env) == []


def test_toolbar_killed_mid_recording_is_recovered(env):
    """工具列當機：ffmpeg 沒收尾，暫存影片和聲音都還在，下次開啟要存好"""
    r = recorder()
    path = r.start((0, 0, 100, 100))
    with open(r._tmp_video, "wb") as f:
        f.write(b"partial" * 200)
    stamps = mod.leftover_recordings()
    assert mod.recover_recording(stamps[0], run=run_ok) == path
    assert os.path.isfile(path) and temp_names(env) == []


def test_recover_does_not_overwrite_existing_video(env):
    r = recorder()
    path = r.start((0, 0, 100, 100))
    with open(r._tmp_video, "wb") as f:
        f.write(b"partial" * 200)
    os.makedirs(env.videos, exist_ok=True)
    with open(path, "wb") as f:
        f.write(b"old")
    out = mod.recover_recording(mod.leftover_recordings()[0], run=run_ok)
    assert out != path and out.endswith("_救回.mp4") and open(path, "rb").read() == b"old"


def test_recover_ignores_path_written_in_note(env):
    """暫存資料夾的內容只是資料，不能決定要把檔案寫去哪裡"""
    stamp = "2026"
    video, audio, _, note = mod.錄影._temp_paths(stamp)
    with open(video, "wb") as f:
        f.write(b"v" * 2000)
    bad = str(env.temp.parent / "別的地方" / "x.mp4")
    with open(note, "w", encoding="utf-8") as f:
        json.dump({"path": bad, "format": None}, f)
    assert mod.recover_recording(stamp) == str(env.videos / "x.mp4")
    assert not os.path.exists(bad)


def test_header_only_video_is_not_reported_as_recovered(env):
    """實測：太早中斷時暫存檔只有 28 位元組的檔頭，播不了，不能顯示救回成功"""
    video, _, _, note = mod.錄影._temp_paths("只有檔頭")
    with open(video, "wb") as f:
        f.write(b"h" * 28)
    with open(note, "w", encoding="utf-8") as f:
        json.dump({"path": "x.mp4"}, f)
    assert mod.recover_recording("只有檔頭") is None and temp_names(env) == []


def test_recover_empty_video_cleans_up(env):
    _, _, _, note = mod.錄影._temp_paths("空的")
    with open(note, "w", encoding="utf-8") as f:
        json.dump({"path": "x.mp4"}, f)
    assert mod.recover_recording("空的") is None and temp_names(env) == []


def test_corrupt_note_does_not_crash_or_delete(env):
    video, _, _, note = mod.錄影._temp_paths("壞的")
    with open(video, "wb") as f:
        f.write(b"v")
    with open(note, "w", encoding="utf-8") as f:
        f.write("{壞掉")
    assert mod.recover_recording("壞的") is None
    assert os.path.isfile(video)


def test_failed_start_stops_audio_when_popen_raises(env):
    stopped = []

    class A(Audio):
        def stop(self):
            stopped.append(1)

    def boom(args, **kw):
        raise OSError("開不起來")
    r = recorder(popen=boom, audio=A)
    with pytest.raises(OSError):
        r.start((0, 0, 100, 100))
    assert stopped == [1] and r.audio is None


def test_audio_stop_error_does_not_lose_video(env):
    class A(Audio):
        def stop(self):
            raise RuntimeError("喇叭拔掉了")
    r = recorder(audio=A)
    path = r.start((0, 0, 100, 100))
    assert r.stop() == path and os.path.isfile(path)


def test_audio_error_is_logged(env):
    class A(Audio):
        error = "錄音失敗：裝置不見了"
    r = recorder(audio=A)
    r.start((0, 0, 100, 100))
    r.stop()
    assert "錄音失敗：裝置不見了" in env.logs


def test_ffmpeg_hang_is_killed_and_video_still_saved(env):
    r = recorder(popen=lambda a, **k: Proc(a, hang=True))
    path = r.start((0, 0, 100, 100))
    proc = r.proc
    assert r.stop() == path and proc.killed


def test_no_video_returns_none_and_logs_reason(env):
    r = recorder(popen=lambda a, **k: Proc(a, writes=False))
    r.start((0, 0, 100, 100))
    with open(r._tmp_log, "wb") as f:
        f.write(b"NVENC out of memory")
    assert r.stop() is None
    assert any("NVENC out of memory" in line for line in env.logs)
    assert temp_names(env) == []


def test_record_file_is_crash_safe():
    args = mod.錄影.region_record_args("ffmpeg.exe", (0, 0, 100, 100), "o.mp4")
    assert "frag_keyframe" in args[args.index("-movflags") + 1]
    assert args[args.index("-g") + 1] == "60"
    assert args[args.index("-flush_packets") + 1] == "1"


def test_no_leftovers_when_folder_missing(tmp_path):
    assert mod.leftover_recordings(str(tmp_path / "沒有")) == []


# --- 工具列 ---

class Label:
    def __init__(self, text):
        self.text = text

    def cget(self, _):
        return self.text

    def configure(self, **kw):
        self.text = kw.get("text", self.text)


def flash_toolbar():
    timers = {}
    tb = SimpleNamespace(_flashing={}, FG="#fff", btn=Label("✂ 截圖"))
    n = iter(range(100))

    def after(ms, fn):
        key = next(n)
        timers[key] = fn
        return key
    tb.after = after
    tb.after_cancel = lambda key: timers.pop(key)
    return tb, timers


def test_two_quick_flashes_restore_true_text():
    """舊版：第二個提示把第一個提示當原字，按鈕永遠停在「✓ 已存影片」"""
    tb, timers = flash_toolbar()
    label = Label("⏺ 錄影")
    mod.Toolbar.flash(tb, "✓ 已存影片", label)
    mod.Toolbar.flash(tb, "這台電腦沒裝字幕工具", label)
    assert len(timers) == 1
    next(iter(timers.values()))()
    assert label.text == "⏺ 錄影" and tb._flashing == {}


def test_flash_defaults_to_main_button():
    tb, timers = flash_toolbar()
    mod.Toolbar.flash(tb, "提示")
    assert tb.btn.text == "提示"
    next(iter(timers.values()))()
    assert tb.btn.text == "✂ 截圖"


def tick_toolbar(**kw):
    import queue
    base = dict(rec_queue=queue.Queue(), subtitle_queue=queue.Queue(), rec_btn=Label("⏹ 00:12"), rec_since=None,
                rec_busy=False, FG="#fff", _flashing={}, flash=Mock(), auto_subtitle=SimpleNamespace(get=lambda: False))
    tb = SimpleNamespace(**{**base, **kw})
    tb._check_stopped = lambda: None
    return tb


def test_idle_button_recovers_from_stale_recording_time():
    tb = tick_toolbar()
    mod.Toolbar._rec_tick_once(tb)
    assert tb.rec_btn.text == "⏺ 錄影"


def test_idle_button_not_overwritten_while_flashing():
    tb = tick_toolbar()
    tb._flashing[tb.rec_btn] = (1, "⏺ 錄影")
    mod.Toolbar._rec_tick_once(tb)
    assert tb.rec_btn.text == "⏹ 00:12"


def test_tick_keeps_running_after_error():
    tb = SimpleNamespace(after=Mock())
    tb._rec_tick = "下一輪"
    tb._rec_tick_once = Mock(side_effect=RuntimeError("壞了"))
    with pytest.raises(RuntimeError):
        mod.Toolbar._rec_tick(tb)
    tb.after.assert_called_once_with(500, "下一輪")


def test_no_sound_device_does_not_fail_started_recording(monkeypatch):
    monkeypatch.setattr(mod.winsound, "Beep", Mock(side_effect=RuntimeError("沒有音效裝置")))
    q = []
    tb = SimpleNamespace(region_rec=SimpleNamespace(start=lambda *a: None), rec_queue=SimpleNamespace(put=q.append))
    mod.Toolbar._region_worker(tb, (0, 0, 100, 100))
    assert q == [("started", None, None)]


def test_no_sound_device_still_reports_stopped(monkeypatch):
    monkeypatch.setattr(mod.winsound, "Beep", Mock(side_effect=RuntimeError("沒有音效裝置")))
    q = []
    tb = SimpleNamespace(region_rec=SimpleNamespace(stop=lambda: "x.mp4"), rec_queue=SimpleNamespace(put=q.append))
    mod.Toolbar._stop_region_worker(tb)
    assert q == [("stopped", "x.mp4", None)]


def test_editor_failure_releases_toolbar_and_keeps_picture(monkeypatch):
    from PIL import Image
    monkeypatch.setattr(mod, "Editor", Mock(side_effect=MemoryError("圖太大")))
    monkeypatch.setattr(mod, "log", lambda t: None)
    tb = SimpleNamespace(attributes=Mock(), ocr_next=False, ai_next=None, edit_next=True, ai_btn=None, rec_next=False,
                         _finish_capture=Mock(), _selector=None)
    img = Image.new("RGB", (20, 20))
    mod.Toolbar.done(tb, img)
    tb._finish_capture.assert_called_once_with(img)


def test_selector_is_released_after_use():
    tb = SimpleNamespace(attributes=Mock(), ocr_next=False, ai_next=None, edit_next=False, ai_btn=None, rec_next=False,
                         _finish_capture=Mock(), _selector=object())
    mod.Toolbar.done(tb, None)
    assert tb._selector is None


def test_recover_worker_makes_subtitles_and_survives_errors(monkeypatch):
    import queue
    results = iter([RuntimeError("壞了"), "a.mp4"])

    def fake(stamp):
        value = next(results)
        if isinstance(value, Exception):
            raise value
        return value
    monkeypatch.setattr(mod, "recover_recording", fake)
    monkeypatch.setattr(mod, "log", lambda t: None)
    tb = SimpleNamespace(subtitle_queue=queue.Queue(), _subtitle_worker=Mock())
    mod.Toolbar._recover_worker(tb, ["1", "2"], True)
    assert tb.subtitle_queue.get_nowait() == "✓ 救回上次的錄影"
    tb._subtitle_worker.assert_called_once_with("a.mp4")
