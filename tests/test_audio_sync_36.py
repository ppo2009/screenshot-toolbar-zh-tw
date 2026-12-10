"""踩坑 36：範圍錄影的電腦聲音要真的對齊畫面（用真的 ffmpeg 合成，量喀聲落在第幾秒）
修前用 -itsoffset，輸入是原始取樣時 ffmpeg 直接忽略，offset 給多少成品都一樣，聲音一律晚 0.3～0.5 秒"""
import importlib.util
import os
import struct
import subprocess
import sys

import pytest

HERE = os.path.dirname(__file__)
sys.path.insert(0, os.path.join(HERE, '..', 'lib'))
spec = importlib.util.spec_from_file_location("截圖_audio_sync_36", os.path.join(HERE, '..', '工具列.py'))
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)

FFMPEG = mod.錄影.find_ffmpeg()
RATE = 48000
pytestmark = [pytest.mark.integration, pytest.mark.skipif(not FFMPEG, reason="這台沒有 ffmpeg")]


def _run(args):
    r = subprocess.run(args, capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW)
    assert r.returncode == 0, r.stderr[-400:]
    return r.stdout


def _make_video(path, with_audio=False):
    args = [FFMPEG, "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi", "-i", "testsrc=size=160x120:rate=30:d=4"]
    if with_audio:  # 當成麥克風：整段很小聲的底噪，不會被誤認成喀聲
        args += ["-f", "lavfi", "-i", f"sine=frequency=200:sample_rate={RATE}:duration=4", "-af", "volume=0.01",
                 "-c:a", "aac"]
    _run(args + ["-c:v", "libx264", "-pix_fmt", "yuv420p", str(path)])


def _make_click_raw(path, click_at=2.0, seconds=5.0):
    """雙聲道 f32le，只有 click_at 秒那 10 毫秒是滿音量"""
    n = int(seconds * RATE)
    start, end = int(click_at * RATE), int((click_at + 0.01) * RATE)
    frames = bytearray()
    for i in range(n):
        v = 0.9 if start <= i < end else 0.0
        frames += struct.pack("<ff", v, v)
    path.write_bytes(bytes(frames))


def _click_second(mp4):
    """解出成品聲音（以影片時間軸 0 秒為起點），回傳喀聲在第幾秒"""
    raw = _run([FFMPEG, "-hide_banner", "-loglevel", "error", "-i", str(mp4), "-map", "0:a",
                "-af", "aresample=async=1:first_pts=0", "-f", "f32le", "-ac", "1", "-ar", str(RATE), "-"])
    vals = struct.unpack(f"<{len(raw) // 4}f", raw)
    return next(i for i, v in enumerate(vals) if abs(v) > 0.3) / RATE


@pytest.mark.parametrize("offset,expected", [(-0.5, 1.5), (0.0, 2.0), (0.4, 2.4)])
def test_pc_audio_lines_up_with_video(tmp_path, offset, expected):
    video, audio, out = tmp_path / "v.mp4", tmp_path / "a.raw", tmp_path / "o.mp4"
    _make_video(video)
    _make_click_raw(audio)
    _run(mod.錄影.mux_args(FFMPEG, str(video), str(audio), ("f32le", RATE, 2), offset, str(out)))
    assert _click_second(out) == pytest.approx(expected, abs=0.03)


def test_pc_audio_lines_up_when_mixed_with_mic(tmp_path):
    video, audio, out = tmp_path / "v.mp4", tmp_path / "a.raw", tmp_path / "o.mp4"
    _make_video(video, with_audio=True)
    _make_click_raw(audio)
    _run(mod.錄影.mux_args(FFMPEG, str(video), str(audio), ("f32le", RATE, 2), -0.5, str(out), has_mic=True))
    assert _click_second(out) == pytest.approx(1.5, abs=0.03)
