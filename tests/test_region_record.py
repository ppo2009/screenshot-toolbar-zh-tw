"""⏺ 錄影圈選範圍：框選後用 ffmpeg（gdigrab）只錄那一塊。用假的程序，不真的錄影"""
import importlib.util
import os
import subprocess
import sys
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'lib'))
spec = importlib.util.spec_from_file_location(
    "截圖_region_record", os.path.join(os.path.dirname(__file__), '..', '工具列.py'))
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)


def _opt(args, name):
    return args[args.index(name) + 1]


def test_args_use_absolute_desktop_coordinates_and_even_size():
    args = mod.錄影.region_record_args("ffmpeg.exe", (-1800, 300, -999, 751), "out.mp4")
    assert _opt(args, "-f") == "gdigrab" and _opt(args, "-i") == "desktop"
    assert (_opt(args, "-offset_x"), _opt(args, "-offset_y")) == ("-1800", "300")  # 左側 LG 是負座標
    assert _opt(args, "-video_size") == "800x450"  # 801×451 奇數 → 偶數
    assert _opt(args, "-c:v") == "h264_nvenc" and args[-1] == "out.mp4"


def test_args_fallback_encoder():
    args = mod.錄影.region_record_args("ffmpeg.exe", (0, 0, 100, 100), "out.mp4", encoder="libx264")
    assert _opt(args, "-c:v") == "libx264"


def test_tiny_region_is_refused():
    with pytest.raises(mod.RecordError, match="範圍太小"):
        mod.錄影.region_record_args("ffmpeg.exe", (0, 0, 10, 10), "out.mp4")


class FakeProc:
    """假的 ffmpeg：communicate（收到 q）時才把影片寫出來，跟真的一樣"""
    def __init__(self, args=None, exits_immediately=False):
        self.args = args
        self.exits = exits_immediately
        self.returncode = 1 if exits_immediately else None
        self.sent = None

    def wait(self, timeout=None):
        if self.exits:
            return 1
        raise subprocess.TimeoutExpired("ffmpeg", timeout)

    def poll(self):
        return self.returncode

    def communicate(self, data=None, timeout=None):
        self.sent = data
        self.returncode = 0
        with open(self.args[-1], "wb") as f:
            f.write(b"video" * 400)  # 1024 位元組以下會被當成沒錄到畫面
        return b"", b""

    def kill(self):
        self.returncode = -9


class FakeAudio:
    """假的錄電腦聲音：start 寫一點資料，記下格式與開始時間"""
    fail = False

    def __init__(self):
        self.format = None
        self.started_at = None
        self.stopped = False

    def start(self, path):
        if FakeAudio.fail:
            raise RuntimeError("沒有喇叭")
        with open(path, "wb") as f:
            f.write(b"\0" * 64)
        self.format, self.started_at = ("f32le", 48000, 2), 100.0

    def stop(self):
        self.stopped = True


@pytest.fixture
def fake_env(monkeypatch, tmp_path):
    monkeypatch.setattr(mod.錄影, "find_ffmpeg", lambda: "ffmpeg.exe")  # 錄影的程式在 錄影.py（拆檔第 2 批）
    monkeypatch.setattr(mod.錄影, "VIDEO_DIR", str(tmp_path / "Videos"))
    tmp = tmp_path / "tmp"
    tmp.mkdir()
    monkeypatch.setattr(mod.錄影.tempfile, "gettempdir", lambda: str(tmp))
    monkeypatch.setattr(mod.time, "time", lambda: 100.5)  # 畫面比聲音晚 0.5 秒開
    monkeypatch.setattr(mod.錄影, "log", lambda text: None)
    FakeAudio.fail = False
    return tmp_path


NO_MIC = '[in#0 @ 0000] "OBS Virtual Camera" (none)\n'
WITH_MIC = NO_MIC + '[in#0 @ 0000] "麥克風排列 (Realtek(R) Audio)" (audio)\n'


def _recorder(popen=None, mux_ok=True, runs=None, devices=NO_MIC):
    runs = runs if runs is not None else []

    def run(args, **kw):
        if "-list_devices" in args:  # 列錄音裝置
            return SimpleNamespace(returncode=1, stderr=devices.encode("utf-8"))
        runs.append(args)
        if mux_ok:
            with open(args[-1], "wb") as f:
                f.write(b"video+audio")
        return SimpleNamespace(returncode=0 if mux_ok else 1, stderr=b"boom")

    return mod.RegionRecorder(popen or (lambda args, **kw: FakeProc(args)), audio_factory=FakeAudio, run=run)


def test_start_records_video_to_temp_with_nvenc(fake_env):
    calls = []

    def popen(args, **kw):
        calls.append(args)
        return FakeProc(args)

    r = _recorder(popen)
    path = r.start((100, 200, 900, 650))
    assert r.is_recording() and path.startswith(str(fake_env / "Videos")) and "範圍錄影_" in path
    assert len(calls) == 1 and _opt(calls[0], "-c:v") == "h264_nvenc"
    assert calls[0][-1].startswith(str(fake_env / "tmp"))  # 錄的時候先寫暫存，合成好才進影片資料夾


def test_full_screen_name(fake_env):
    assert "全螢幕錄影_" in _recorder().start((0, 0, 3440, 1440), "全螢幕錄影")


def test_start_falls_back_to_cpu_encoder_when_nvenc_fails(fake_env):
    calls = []

    def popen(args, **kw):
        calls.append(_opt(args, "-c:v"))
        return FakeProc(args, exits_immediately=len(calls) == 1)

    r = _recorder(popen)
    r.start((100, 200, 900, 650))
    assert calls == ["h264_nvenc", "libx264"] and r.is_recording()


def test_start_reports_failure_when_both_encoders_fail(fake_env):
    r = _recorder(lambda args, **kw: FakeProc(args, exits_immediately=True))
    with pytest.raises(mod.RecordError, match="啟動失敗"):
        r.start((100, 200, 900, 650))
    assert not r.is_recording() and r.audio is None  # 錄音也要一起關掉


def test_missing_ffmpeg_is_reported(monkeypatch):
    monkeypatch.setattr(mod.錄影, "find_ffmpeg", lambda: None)
    with pytest.raises(mod.RecordError, match="找不到 ffmpeg"):
        mod.RegionRecorder(Mock(), audio_factory=FakeAudio).start((0, 0, 100, 100))


def test_stop_merges_computer_sound_and_cleans_temp(fake_env):
    runs = []
    r = _recorder(runs=runs)
    path = r.start((100, 200, 900, 650))
    proc, audio = r.proc, r.audio
    assert r.stop() == path and proc.sent == b"q" and audio.stopped
    assert open(path, "rb").read() == b"video+audio"
    args = runs[0]
    assert _opt(args, "-f") == "f32le" and _opt(args, "-ar") == "48000" and _opt(args, "-c:v") == "copy"
    # 聲音比畫面早開始 0.75 秒：合成時剪掉聲音開頭這一段（踩坑 36：-itsoffset 對原始取樣無效）
    assert _opt(args, "-filter_complex") == f"[1:a]atrim=start={-(100.0 - 100.5 - mod.錄影.VIDEO_LAG):.3f},asetpts=PTS-STARTPTS[a]"
    assert list((fake_env / "tmp").iterdir()) == []  # 暫存的畫面與聲音都清掉
    assert r.stop() is None  # 重複停止不出錯


def test_mux_failure_still_saves_video_without_sound(fake_env):
    r = _recorder(mux_ok=False)
    path = r.start((100, 200, 900, 650))
    assert r.stop() == path and open(path, "rb").read() == b"video" * 400
    assert list((fake_env / "tmp").iterdir()) == []


def test_sound_failure_still_records_video(fake_env):
    FakeAudio.fail = True
    runs = []
    r = _recorder(runs=runs)
    path = r.start((100, 200, 900, 650))
    assert r.is_recording() and r.audio is None
    assert r.stop() == path and runs == [] and open(path, "rb").read() == b"video" * 400


def test_find_microphone_reads_dshow_list():
    run = lambda args, **kw: SimpleNamespace(stderr=WITH_MIC.encode("utf-8"))
    assert mod.錄影.find_microphone("ffmpeg.exe", run) == "麥克風排列 (Realtek(R) Audio)"
    run = lambda args, **kw: SimpleNamespace(stderr=NO_MIC.encode("utf-8"))
    assert mod.錄影.find_microphone("ffmpeg.exe", run) is None  # 桌機：只有 OBS 虛擬攝影機


def test_find_microphone_survives_ffmpeg_error():
    def run(args, **kw):
        raise OSError("壞了")
    assert mod.錄影.find_microphone("ffmpeg.exe", run) is None


def test_microphone_recorded_with_video_and_mixed_with_computer_sound(fake_env):
    """筆電有麥克風：說話聲跟畫面同一個 ffmpeg 錄，停止時再跟電腦聲音混在一起"""
    calls, runs = [], []

    def popen(args, **kw):
        calls.append(args)
        return FakeProc(args)

    r = _recorder(popen, runs=runs, devices=WITH_MIC)
    path = r.start((100, 200, 900, 650))
    args = calls[0]
    assert _opt(args, "-f") == "gdigrab" and "audio=麥克風排列 (Realtek(R) Audio)" in args
    assert r.mic == "麥克風排列 (Realtek(R) Audio)"
    assert r.stop() == path
    assert any("amix=inputs=2" in a for a in runs[0])


def test_microphone_busy_falls_back_to_video_only(fake_env):
    """麥克風被別的程式佔住：帶麥克風的 ffmpeg 開不起來，退成不帶麥克風，錄影照樣開始"""
    calls = []

    def popen(args, **kw):
        has_mic = any(str(a).startswith("audio=") for a in args)
        calls.append(has_mic)
        return FakeProc(args, exits_immediately=has_mic)

    r = _recorder(popen, devices=WITH_MIC)
    r.start((100, 200, 900, 650))
    assert calls == [True, True, False] and r.is_recording() and r.mic is None


def test_microphone_only_when_computer_sound_fails(fake_env):
    FakeAudio.fail = True
    runs = []
    r = _recorder(runs=runs, devices=WITH_MIC)
    path = r.start((100, 200, 900, 650))
    assert r.stop() == path and runs == []  # 畫面檔裡已經有麥克風，直接存
    assert open(path, "rb").read() == b"video" * 400


def test_record_args_with_mic_map_video_and_mic():
    args = mod.錄影.region_record_args("ffmpeg.exe", (0, 0, 100, 100), "out.mp4", mic="Mic")
    assert args[args.index("dshow") - 1] == "-f" and _opt(args, "-c:a") == "aac"
    assert args.count("-map") == 2


def test_mux_args_keep_video_and_add_aac():
    args = mod.錄影.mux_args("ffmpeg.exe", "v.mp4", "a.raw", ("s16le", 44100, 2), 0.75, "out.mp4")
    assert _opt(args, "-filter_complex") == "[1:a]adelay=750:all=1[a]"
    assert "-itsoffset" not in args and _opt(args, "-f") == "s16le" and _opt(args, "-c:a") == "aac"
    assert args[-1] == "out.mp4" and args.count("-map") == 2


def test_bundled_ffmpeg_is_first_choice():
    # 工具資料夾的名稱不一定叫「截圖工具」（別人下載後可能改名），只看是不是旁邊的 bin\ffmpeg.exe
    assert mod.錄影.FFMPEG_CANDIDATES[0] == os.path.join(mod.錄影.HERE, "bin", "ffmpeg.exe")


def _toolbar(**kw):
    base = {"rec_busy": False, "rec_since": None, "capture": Mock(), "toggle_record": Mock(),
            "region_rec": SimpleNamespace(is_recording=lambda: False)}
    return SimpleNamespace(**{**base, **kw})


def test_record_button_selects_region_when_idle():
    tb = _toolbar()
    mod.Toolbar.record_button(tb)
    tb.capture.assert_called_once_with(rec=True)
    tb.toggle_record.assert_not_called()


def test_record_button_stops_when_recording():
    tb = _toolbar(region_rec=SimpleNamespace(is_recording=lambda: True))
    mod.Toolbar.record_button(tb)
    tb.toggle_record.assert_called_once_with()
    tb.capture.assert_not_called()


def test_full_screen_record_uses_monitor_under_cursor(monkeypatch):
    """Ctrl+Shift+R 沒在錄：錄滑鼠所在的整個螢幕（不再靠 OBS）"""
    rect = SimpleNamespace(left=-1920, top=213, right=0, bottom=1293)
    monkeypatch.setattr(mod, "cursor_monitor_info", lambda: SimpleNamespace(rcMonitor=rect))
    tb = SimpleNamespace(rec_busy=False, region_rec=SimpleNamespace(is_recording=lambda: False),
                         _start_region_record=Mock())
    mod.Toolbar.toggle_record(tb)
    tb._start_region_record.assert_called_once_with((-1920, 213, 0, 1293), "全螢幕錄影")


def test_record_button_ignored_while_busy():
    tb = _toolbar(rec_busy=True)
    mod.Toolbar.record_button(tb)
    tb.capture.assert_not_called()
    tb.toggle_record.assert_not_called()


def test_toggle_record_stops_region_recording_first(monkeypatch):
    """Ctrl+Shift+R 在範圍錄影中按下：停掉範圍錄影，不去開 OBS"""
    started = []
    monkeypatch.setattr(mod.threading, "Thread", lambda target, daemon: SimpleNamespace(start=lambda: started.append(target)))
    labels = []
    tb = SimpleNamespace(rec_busy=False, region_rec=SimpleNamespace(is_recording=lambda: True), FG="#fff",
                         rec_btn=SimpleNamespace(configure=lambda **kw: labels.append(kw["text"])),
                         _stop_region_worker=Mock(), _toggle_worker=Mock())
    mod.Toolbar.toggle_record(tb)
    assert started == [tb._stop_region_worker] and labels == ["⏳ 存檔中…"] and tb.rec_busy is True


def test_done_with_rec_flag_starts_region_record_without_copying():
    from PIL import Image
    tb = SimpleNamespace(attributes=Mock(), ocr_next=False, ai_next=None, edit_next=False, ai_btn=None, rec_next=True,
                         busy=True, _selector=SimpleNamespace(region=(1, 2, 300, 400)),
                         rec_busy=False, region_rec=SimpleNamespace(is_recording=lambda: False),
                         _start_region_record=Mock(), _finish_capture=Mock())
    mod.Toolbar.done(tb, Image.new("RGB", (299, 398)))
    tb._start_region_record.assert_called_once_with((1, 2, 300, 400))
    tb._finish_capture.assert_not_called()
    assert tb.busy is False and tb.rec_next is False


def test_cancelled_region_select_does_not_record():
    tb = SimpleNamespace(attributes=Mock(), ocr_next=False, ai_next=None, edit_next=False, ai_btn=None, rec_next=True,
                         _start_region_record=Mock(), _finish_capture=Mock())
    mod.Toolbar.done(tb, None)
    tb._start_region_record.assert_not_called()
    tb._finish_capture.assert_called_once_with(None)
    assert tb.rec_next is False


def test_region_error_message_shown_on_button(monkeypatch):
    monkeypatch.setattr(mod.winsound, "MessageBeep", lambda *a: None)
    q = []
    tb = SimpleNamespace(region_rec=SimpleNamespace(start=Mock(side_effect=mod.RecordError("範圍太小"))),
                         rec_queue=SimpleNamespace(put=q.append))
    mod.Toolbar._region_worker(tb, (0, 0, 5, 5))
    assert q == [("error", "✗ 範圍太小", None)]


def test_ffmpeg_dying_mid_recording_is_noticed(monkeypatch):
    """ffmpeg 自己結束（例如螢幕設定變動）：按鈕不能一直顯示錄影中"""
    q = []
    monkeypatch.setattr(mod, "quiet_beep", lambda *a: None)
    dead = SimpleNamespace(proc=object(), is_recording=lambda: False, stop=lambda: "x.mp4")
    tb = SimpleNamespace(rec_since=1.0, rec_busy=False, region_rec=dead, rec_queue=SimpleNamespace(put=q.append),
                         FG="#fff", rec_btn=Mock(),
                         recorder=SimpleNamespace(is_recording=lambda: pytest.fail("範圍錄影中不該去問 OBS")))
    tb._stop_region_worker = lambda: mod.Toolbar._stop_region_worker(tb)
    started = []
    monkeypatch.setattr(mod.threading, "Thread", lambda target, daemon: SimpleNamespace(start=lambda: started.append(target)))
    mod.Toolbar._check_stopped(tb)
    assert tb.rec_busy is True and started == [tb._stop_region_worker]  # 收尾時要佔住，不能又開新錄影
    mod.Toolbar._check_stopped(tb)
    assert len(started) == 1  # 檢查很多次也只收尾一次
    started[0]()
    assert q == [("stopped", "x.mp4", None)]


def test_region_recording_alive_is_not_stopped():
    q = []
    alive = SimpleNamespace(proc=object(), is_recording=lambda: True)
    tb = SimpleNamespace(rec_since=1.0, rec_busy=False, region_rec=alive, rec_queue=SimpleNamespace(put=q.append),
                         recorder=SimpleNamespace(is_recording=lambda: False))
    mod.Toolbar._check_stopped(tb)
    assert q == []


@pytest.mark.parametrize("package", ["PIL", "comtypes"])
def test_third_party_packages_are_bundled_in_lib(package):
    """launch_tool() 從背景開的程式讀不到使用者的套件資料夾，用到的套件一定要在 lib 裡有一份
    （10/30 實況：錄音用的 comtypes 沒放進 lib，工具列一開就結束）"""
    lib = os.path.join(os.path.dirname(__file__), '..', 'lib')
    assert os.path.isfile(os.path.join(lib, package, "__init__.py"))


def test_menu_keeps_full_screen_record_and_adds_region():
    src = open(spec.origin, encoding="utf-8").read()
    # 選單 2026-12-02 整理過（分組、快捷鍵靠右），兩項還在、做的事不變；完整檢查在 test_menu_layout
    assert 'label="⏺ 圈選範圍錄影（再按一次停止）", command=self.record_button' in src
    assert 'label="🎬 錄整個畫面／停止", accelerator="Ctrl+Shift+R", command=self.toggle_record' in src
    assert 'self.bind("<<HotkeyRec>>", lambda e: self.toggle_record())' in src
    assert "def start_region(" not in src and "restore_video" not in src  # OBS 範圍錄影已整段拿掉
    assert "ObsRecorder" not in src and "obsws_python" not in src  # 錄影不再靠 OBS（10/30 起 OBS 抓不到畫面）
