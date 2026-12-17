"""範圍錄影與錄完自動加字幕（從 截圖.pyw 拆出來，2026-11-14 拆檔第 2 批）。

ffmpeg 錄畫面＋WASAPI loopback 錄電腦聲音，停止時合成進「影片」資料夾；工具列被關、當機時留下的暫存錄影，
下次開啟再救回。錄好後叫另一個 Python 環境跑「字幕工具.py」加中文字幕。
"""
import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
from datetime import datetime

import loopback_audio  # 錄電腦播出來的聲音（自己寫的，放在旁邊；lib 只放 pip 裝的套件，會整個被換掉，踩坑 98）
import process_win  # 子程序的壽命綁在工具列身上
import 本機設定
from 工具紀錄 import log

HERE = os.path.dirname(os.path.abspath(__file__))
VIDEO_DIR = os.path.join(os.path.expanduser("~"), "Videos")


# --- 範圍錄影（ffmpeg）------------------------------------------------------
# OBS 在這台電腦抓不到畫面（10/30 實測：主螢幕改成 10 位元 HDR 後，OBS 所有擷取來源都是 0×0、錄出整支全黑），
# 範圍錄影改用 ffmpeg 的 gdigrab：跟截圖同一種抓法，座標就是虛擬桌面實體像素，實測跟截圖逐像素相同
FFMPEG_CANDIDATES = [os.path.join(HERE, "bin", "ffmpeg.exe")] + [p for p in [本機設定.設定["ffmpeg"]] if p]


class RecordError(Exception):
    """要直接顯示在錄影按鈕上的短訊息"""


def find_ffmpeg():
    return next((p for p in FFMPEG_CANDIDATES if os.path.isfile(p)), None) or shutil.which("ffmpeg")


def find_microphone(ffmpeg, run=subprocess.run):
    """回傳第一個麥克風的名稱（ffmpeg 列出的 dshow 錄音裝置）；沒有就 None。桌機沒接麥克風、筆電有"""
    try:
        r = run([ffmpeg, "-hide_banner", "-list_devices", "true", "-f", "dshow", "-i", "dummy"],
                capture_output=True, timeout=10, creationflags=subprocess.CREATE_NO_WINDOW)
    except (OSError, subprocess.SubprocessError):
        return None
    text = (r.stderr or b"").decode("utf-8", "replace")
    m = re.search(r'"([^"]+)" \(audio\)', text)
    return m.group(1) if m else None


def region_record_args(ffmpeg, region, path, encoder="h264_nvenc", mic=None):
    """region 是虛擬桌面實體像素 (x0, y0, x1, y1)；寬高取偶數，影片編碼器不收奇數。
    有麥克風就跟畫面在同一個 ffmpeg 裡錄，說話跟畫面自然對齊"""
    x0, y0, x1, y1 = region
    w, h = (x1 - x0) // 2 * 2, (y1 - y0) // 2 * 2
    if w < 16 or h < 16:
        raise RecordError("範圍太小")
    if encoder == "h264_nvenc":  # 顯示卡壓縮，不吃處理器
        codec = ["-c:v", "h264_nvenc", "-preset", "p4", "-cq", "23"]
    else:
        codec = ["-c:v", "libx264", "-preset", "veryfast", "-crf", "23"]
    mic_in = ["-f", "dshow", "-audio_buffer_size", "50", "-i", f"audio={mic}"] if mic else []
    mic_out = ["-map", "0:v", "-map", "1:a", "-c:a", "aac", "-b:a", "160k"] if mic else []
    # 邊錄邊分段寫進檔案（每 2 秒一段）：一般 MP4 要收尾才播得了，當機或斷電整支都救不回來
    return [ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-f", "gdigrab", "-framerate", "30",
            "-draw_mouse", "1", "-offset_x", str(x0), "-offset_y", str(y0), "-video_size", f"{w}x{h}",
            "-i", "desktop", *mic_in, *mic_out, *codec, "-g", "60", "-pix_fmt", "yuv420p", "-flush_packets", "1",
            "-movflags", "+frag_keyframe+empty_moov+default_base_moof", path]  # 不立刻寫進硬碟的話，中斷時還是沒東西可救


VIDEO_LAG = 0.25  # ffmpeg 開起來到抓到第一格大約慢這麼多秒，合成時拿來對齊聲音


def audio_shift_filter(offset):
    """把電腦聲音對齊畫面的濾鏡：offset＜0（聲音比畫面早開始，平常都是這樣）就剪掉開頭；＞0 就在前面補靜音。
    不能用 -itsoffset：輸入是原始取樣（f32le）時 ffmpeg 直接忽略它，聲音永遠晚 0.3～0.5 秒（踩坑 36）"""
    if offset < 0:
        return f"atrim=start={-offset:.3f},asetpts=PTS-STARTPTS"
    if offset > 0:
        return f"adelay={round(offset * 1000)}:all=1"
    return "anull"


def mux_args(ffmpeg, video, audio, audio_format, offset, out, has_mic=False):
    """畫面＋電腦聲音合成一支影片；畫面不重壓，只把聲音轉成 AAC。offset＝電腦聲音比畫面晚開始幾秒。
    畫面檔裡已經有麥克風聲音時，兩種聲音混在一起（不壓低音量）"""
    fmt, rate, channels = audio_format
    shift = audio_shift_filter(offset)
    if has_mic:
        # 麥克風常是單聲道，混音會跟著第一個來源變單聲道，所以固定輸出雙聲道；麥克風錄在畫面檔裡，本來就對齊
        audio_map = ["-filter_complex", f"[1:a]{shift}[pc];[0:a][pc]amix=inputs=2:duration=first:normalize=0[a]",
                     "-map", "[a]", "-ac", "2"]
    else:
        audio_map = ["-filter_complex", f"[1:a]{shift}[a]", "-map", "[a]"]
    return [ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-i", video,
            "-f", fmt, "-ar", str(rate), "-ac", str(channels), "-i", audio,
            "-map", "0:v", *audio_map, "-c:v", "copy", "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", out]


STOP_WAIT = 60  # 等 ffmpeg 收尾幾秒；電腦很忙時 10 秒可能不夠，砍掉就少最後幾秒
MIN_RECOVER_BYTES = 1024  # 比這還小的暫存影片只有檔頭（實測 28 位元組），沒有畫面


def _remove_files(paths):
    for tmp in paths:
        try:
            if os.path.isfile(tmp):
                os.remove(tmp)
        except OSError:
            pass


def mux_timeout(*paths):
    """合成最多等幾秒：正常遠比這快，只用來認出卡死（每秒處理不到 2 MB），長錄影不會被誤殺"""
    return 120 + sum(os.path.getsize(p) for p in paths) / 2_000_000


def finish_recording(ffmpeg, video, audio_file, audio_format, offset, path, has_mic, run=subprocess.run):
    """把暫存的畫面、聲音變成正式影片。出錯時丟出例外，暫存檔由呼叫的人保留，影片才不會不見"""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    if audio_format and audio_file and os.path.isfile(audio_file) and os.path.getsize(audio_file) > 0:
        try:
            r = run(mux_args(ffmpeg, video, audio_file, audio_format, offset, path, has_mic=has_mic),
                    capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW, timeout=mux_timeout(video, audio_file))
        except subprocess.TimeoutExpired as ex:  # 沒有時限的話，按鈕會一直停在「存檔中」（踩坑 83）
            log(f"畫面和聲音合成卡住 {ex.timeout:.0f} 秒，改存沒有聲音的影片")
        else:
            if r.returncode == 0 and os.path.isfile(path):
                return path
            log(f"畫面和聲音合成失敗，改存沒有聲音的影片：{(r.stderr or b'')[-300:]!r}")
    shutil.move(video, path)
    return path


def _temp_paths(stamp, folder=None):
    folder = folder or tempfile.gettempdir()
    return (os.path.join(folder, f"截圖工具錄影_{stamp}.mp4"), os.path.join(folder, f"截圖工具錄音_{stamp}.raw"),
            os.path.join(folder, f"截圖工具錄影_{stamp}.log"), os.path.join(folder, f"截圖工具錄影_{stamp}.json"))


def leftover_recordings(folder=None):
    """上次沒收尾的錄影（工具列被關、當機、斷電）。只回傳清單，開始錄新影片前先拍下來，才不會動到新的"""
    folder = folder or tempfile.gettempdir()
    try:
        names = os.listdir(folder)
    except OSError:
        return []
    return [n[len("截圖工具錄影_"):-len(".json")] for n in names if n.startswith("截圖工具錄影_") and n.endswith(".json")]


def recover_recording(stamp, folder=None, ffmpeg=None, run=subprocess.run):
    """救回一支沒收尾的錄影；成功回傳影片路徑。救不回來就留著暫存檔，下次再試"""
    video, audio, err, note = _temp_paths(stamp, folder)
    temps = (video, audio, err, note)
    try:
        with open(note, encoding="utf-8") as f:
            info = json.load(f)
        name = os.path.basename(info["path"])  # 只取檔名、固定放影片資料夾：暫存資料夾的內容不能決定要寫到哪裡
    except (OSError, ValueError, KeyError, TypeError) as ex:
        log(f"救回錄影失敗（紀錄壞了）：{ex!r}")
        return None
    if not os.path.isfile(video) or os.path.getsize(video) < MIN_RECOVER_BYTES:
        log(f"上次的錄影沒有畫面，略過：{stamp}")  # 只有檔頭沒有畫面：播不了，不能說救回了
        _remove_files(temps)
        return None
    stem, ext = os.path.splitext(os.path.join(VIDEO_DIR, name))
    path = f"{stem}{ext}" if not os.path.exists(f"{stem}{ext}") else f"{stem}_救回{ext}"
    fmt = info.get("format")
    try:
        finish_recording(ffmpeg or find_ffmpeg(), video, audio, tuple(fmt) if fmt else None, info.get("offset", 0), path,
                         bool(info.get("mic")), run)
    except (OSError, subprocess.SubprocessError, TypeError) as ex:
        log(f"救回錄影失敗，暫存檔留著：{video}，{ex!r}")
        return None
    _remove_files(temps)
    log(f"救回上次沒收尾的錄影：{path}")
    return path


class RegionRecorder:
    """ffmpeg 錄畫面＋WASAPI loopback 錄電腦聲音，各自寫暫存檔，停止時合成進「影片」資料夾。
    錄音失敗只會少聲音，畫面照樣存"""

    def __init__(self, popen=subprocess.Popen, audio_factory=None, run=subprocess.run):
        self.proc = None
        self.path = None
        self._popen = popen
        self._run = run
        self._audio_factory = audio_factory or loopback_audio.LoopbackRecorder
        self.audio = None
        self.mic = None  # 這次有沒有錄到麥克風（名稱）
        self._job = None  # 正在錄的 ffmpeg 綁在工具列身上的代號；錄完要還（process_win.release_job）

    def _release_job(self):
        job, self._job = self._job, None
        process_win.release_job(job)

    def is_recording(self):
        return self.proc is not None and self.proc.poll() is None

    def start(self, region, name="範圍錄影"):
        ffmpeg = find_ffmpeg()
        if not ffmpeg:
            raise RecordError("找不到 ffmpeg")
        if not self.is_recording():  # 上一支沒走到 stop 就結束的話，代號還留著；正在錄的絕對不能還（還了就被砍掉）
            self._release_job()
        os.makedirs(VIDEO_DIR, exist_ok=True)
        stamp = datetime.now().strftime("%Y-%m-%d %H-%M-%S")
        self.path = os.path.join(VIDEO_DIR, f"{name}_{stamp}.mp4")
        self._tmp_video, self._tmp_audio, self._tmp_log, self._tmp_note = _temp_paths(stamp)
        self.audio = self._audio_factory()
        try:  # 聲音先開：開錄音很快，開畫面要等 1 秒確認編碼器
            self.audio.start(self._tmp_audio)
        except Exception as ex:
            log(f"錄電腦聲音失敗，這次只錄畫面：{ex}")  # 錄音的背景在 start() 失敗時已自己收掉（踩坑 38）
            self.audio = None
        try:
            mic = find_microphone(ffmpeg, self._run)
            # 先試顯示卡壓縮＋麥克風；麥克風被別的程式佔住打不開就退成只錄畫面，不能讓整個錄影開不起來
            for self.mic in ([mic, None] if mic else [None]):
                for encoder in ("h264_nvenc", "libx264"):
                    self._video_started = time.time()
                    with open(self._tmp_log, "wb") as err:
                        proc = self._popen(region_record_args(ffmpeg, region, self._tmp_video, encoder, self.mic),
                                           stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=err,
                                           creationflags=subprocess.CREATE_NO_WINDOW)
                    job = process_win.tie_to_parent(proc)  # 工具列不見時，錄影不能在背景一直跑到硬碟滿
                    try:
                        proc.wait(timeout=1.0)  # 1 秒內就結束＝啟動失敗（例如沒有 NVIDIA 編碼器），換下一種
                    except subprocess.TimeoutExpired:
                        self.proc, self._job = proc, job
                        if mic and not self.mic:
                            log(f"麥克風「{mic}」打不開，這次沒錄到說話聲")
                        self._write_note()
                        return self.path
                    process_win.release_job(job)  # 這種沒開成、程序已經結束：代號馬上還
        except Exception:
            self._stop_audio()  # 開到一半出錯：錄音不能留在背景繼續寫檔
            raise
        self._stop_audio()
        log(f"錄影啟動失敗：{self._ffmpeg_error()}")
        _remove_files((self._tmp_video, self._tmp_audio, self._tmp_log))
        raise RecordError("錄影啟動失敗")

    def _audio_offset(self, audio):
        started = getattr(audio, "started_at", None)
        return started - self._video_started - VIDEO_LAG if started is not None else 0

    def _write_note(self):
        """記下合成要用的資料：程式中途不見，下次開啟才救得回來"""
        try:
            with open(self._tmp_note, "w", encoding="utf-8") as f:
                json.dump({"path": self.path, "mic": bool(self.mic), "offset": self._audio_offset(self.audio),
                           "format": list(self.audio.format) if self.audio and self.audio.format else None}, f)
        except OSError as ex:
            log(f"寫錄影紀錄失敗：{ex!r}")

    def _stop_audio(self):
        audio, self.audio = self.audio, None
        if audio:
            try:
                audio.stop()
            except Exception as ex:  # 少聲音沒關係，不能因此丟掉畫面
                log(f"停止錄音失敗：{ex!r}")
            if getattr(audio, "error", None):
                log(audio.error)
        return audio

    def _ffmpeg_error(self):
        try:
            with open(self._tmp_log, "rb") as f:
                return f.read()[-300:].decode("utf-8", "replace")
        except OSError:
            return "（沒有訊息）"

    def _kill(self, proc):
        """強制結束並等它真的結束：還沒結束時暫存影片被它佔著，搬不走也刪不掉"""
        try:
            proc.kill()
            proc.wait(timeout=5)
        except (subprocess.TimeoutExpired, OSError) as ex:
            log(f"ffmpeg 強制結束不順利：{ex!r}")

    def stop(self):
        """送 q 讓 ffmpeg 收尾，再合成聲音；回傳影片路徑。存不起來就回傳 None，暫存檔留著，下次開啟再救"""
        proc, self.proc = self.proc, None
        if proc is None:
            return None
        try:
            try:
                proc.communicate(b"q", timeout=STOP_WAIT)
            except (subprocess.TimeoutExpired, OSError, ValueError):
                self._kill(proc)
        finally:  # 不管前面怎麼出錯，代號要還、錄音要停，不然會在背景一直寫檔
            self._release_job()
            audio = self._stop_audio()
        temps = (self._tmp_video, self._tmp_audio, self._tmp_log, self._tmp_note)
        if not os.path.isfile(self._tmp_video) or os.path.getsize(self._tmp_video) < MIN_RECOVER_BYTES:
            log(f"沒有錄到畫面：{self._ffmpeg_error()}")
            _remove_files(temps)
            return None
        try:
            finish_recording(find_ffmpeg(), self._tmp_video, self._tmp_audio, audio.format if audio else None,
                             self._audio_offset(audio), self.path, bool(self.mic), self._run)
        except (OSError, subprocess.SubprocessError) as ex:
            log(f"影片存檔失敗，暫存檔留著，下次開啟工具會再救：{self._tmp_video}，{ex!r}")
            return None
        _remove_files(temps)
        return self.path


# --- 錄完自動加中文字幕 -----------------------------------------------------
# 語音辨識（faster-whisper）裝在別的 Python 環境，工具列的 Python 3.14 裝不了，所以叫它跑「字幕工具.py」
SUBTITLE_PYTHON = 本機設定.設定["字幕Python"]  # 裝了 faster-whisper 的 python.exe；空的＝不加字幕
SUBTITLE_MODELS = 本機設定.設定["字幕模型資料夾"]
SUBTITLE_SCRIPT = os.path.join(HERE, "字幕工具.py")
SUBTITLE_TIMEOUT = 6 * 3600
subtitle_lock = threading.Lock()  # 一次只做一支，連錄好幾支時才不會把 CPU 吃滿


def subtitle_args(video, ffmpeg):
    return [SUBTITLE_PYTHON, "-I", "-X", "utf8", SUBTITLE_SCRIPT, video, "--ffmpeg", ffmpeg, "--模型", SUBTITLE_MODELS]


def subtitle_message(returncode, stdout):
    """把字幕工具最後一行的 JSON 變成工具列要閃的字"""
    try:
        info = json.loads((stdout or "").strip().splitlines()[-1])
    except (IndexError, ValueError):
        info = {}
    state = info.get("狀態")
    if returncode == 0 and state == "完成":
        if info.get("語言") in ("zh", "yue"):
            return "✓ 中文字幕好了"
        return f"✓ 字幕好了（{info.get('語言')}，未翻譯）"
    if returncode == 0 and state == "沒有語音":
        return "這支影片沒聽到人聲"
    log(f"字幕失敗：代碼 {returncode}，{(stdout or '')[-500:]}")
    return "✗ 字幕失敗"


def make_subtitles(video, ffmpeg=None, run=subprocess.run):
    """影片已經存好才呼叫；失敗只少字幕，不影響影片。回傳工具列要閃的字"""
    ffmpeg = ffmpeg or find_ffmpeg()
    if not (ffmpeg and os.path.isfile(SUBTITLE_PYTHON) and os.path.isdir(SUBTITLE_MODELS)):
        log("這台電腦沒有語音辨識工具，這支影片不加字幕")
        return "這台電腦沒裝字幕工具"
    with subtitle_lock:
        try:
            # 沒有主控台的 pythonw 開主控台程式會跳黑色視窗；優先權調低，錄下一支或做別的事時才不會卡
            r = run(subtitle_args(video, ffmpeg), capture_output=True, text=True, encoding="utf-8", errors="replace",
                    timeout=SUBTITLE_TIMEOUT, creationflags=subprocess.CREATE_NO_WINDOW | subprocess.BELOW_NORMAL_PRIORITY_CLASS)
        except (OSError, subprocess.SubprocessError) as ex:
            log(f"字幕失敗：{ex!r}")
            return "✗ 字幕失敗"
    return subtitle_message(r.returncode, r.stdout)
