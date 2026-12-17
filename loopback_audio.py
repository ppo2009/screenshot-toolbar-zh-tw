"""錄「電腦播出來的聲音」（Windows WASAPI loopback）：喇叭正在播什麼就錄什麼，不需要麥克風、不需要另外安裝套件。
錄成原始取樣檔（.raw），格式由 sample_format() 告訴 ffmpeg，錄完再跟畫面合成一支影片。"""
import ctypes
import threading
import time
from ctypes import POINTER, c_int64, c_uint32, c_uint64, c_void_p
from ctypes.wintypes import DWORD, WORD

import comtypes
from comtypes import COMMETHOD, GUID, HRESULT, IUnknown

CLSID_MMDeviceEnumerator = GUID("{BCDE0395-E52F-467C-8E3D-C4579291692E}")
E_RENDER, E_CONSOLE = 0, 0
AUDCLNT_SHAREMODE_SHARED = 0
AUDCLNT_STREAMFLAGS_LOOPBACK = 0x00020000
AUDCLNT_BUFFERFLAGS_SILENT = 0x2
WAVE_FORMAT_PCM, WAVE_FORMAT_IEEE_FLOAT, WAVE_FORMAT_EXTENSIBLE = 1, 3, 0xFFFE
KSDATAFORMAT_SUBTYPE_IEEE_FLOAT = GUID("{00000003-0000-0010-8000-00AA00389B71}")


class WAVEFORMATEX(ctypes.Structure):
    _pack_ = 1
    _fields_ = [("wFormatTag", WORD), ("nChannels", WORD), ("nSamplesPerSec", DWORD), ("nAvgBytesPerSec", DWORD),
                ("nBlockAlign", WORD), ("wBitsPerSample", WORD), ("cbSize", WORD)]


class WAVEFORMATEXTENSIBLE(ctypes.Structure):
    _pack_ = 1
    _fields_ = [("Format", WAVEFORMATEX), ("wValidBitsPerSample", WORD), ("dwChannelMask", DWORD),
                ("SubFormat", GUID)]


class IAudioCaptureClient(IUnknown):
    _iid_ = GUID("{C8ADBD64-E71E-48A0-A4DE-185C395CD317}")
    _methods_ = [
        COMMETHOD([], HRESULT, "GetBuffer", (["out"], POINTER(c_void_p), "data"), (["out"], POINTER(c_uint32), "frames"),
                  (["out"], POINTER(DWORD), "flags"), (["out"], POINTER(c_uint64), "pos"),
                  (["out"], POINTER(c_uint64), "qpc")),
        COMMETHOD([], HRESULT, "ReleaseBuffer", (["in"], c_uint32, "frames")),
        COMMETHOD([], HRESULT, "GetNextPacketSize", (["out"], POINTER(c_uint32), "frames")),
    ]


class IAudioClient(IUnknown):
    _iid_ = GUID("{1CB9AD4C-DBFA-4C32-B178-C2F568A703B2}")
    _methods_ = [
        COMMETHOD([], HRESULT, "Initialize", (["in"], DWORD, "mode"), (["in"], DWORD, "flags"),
                  (["in"], c_int64, "buffer"), (["in"], c_int64, "period"), (["in"], POINTER(WAVEFORMATEX), "fmt"),
                  (["in"], POINTER(GUID), "session")),
        COMMETHOD([], HRESULT, "GetBufferSize", (["out"], POINTER(c_uint32), "frames")),
        COMMETHOD([], HRESULT, "GetStreamLatency", (["out"], POINTER(c_int64), "latency")),
        COMMETHOD([], HRESULT, "GetCurrentPadding", (["out"], POINTER(c_uint32), "frames")),
        COMMETHOD([], HRESULT, "IsFormatSupported", (["in"], DWORD, "mode"), (["in"], POINTER(WAVEFORMATEX), "fmt"),
                  (["out"], POINTER(POINTER(WAVEFORMATEX)), "closest")),
        COMMETHOD([], HRESULT, "GetMixFormat", (["out"], POINTER(POINTER(WAVEFORMATEX)), "fmt")),
        COMMETHOD([], HRESULT, "GetDevicePeriod", (["out"], POINTER(c_int64), "default"),
                  (["out"], POINTER(c_int64), "minimum")),
        COMMETHOD([], HRESULT, "Start"),
        COMMETHOD([], HRESULT, "Stop"),
        COMMETHOD([], HRESULT, "Reset"),
        COMMETHOD([], HRESULT, "SetEventHandle", (["in"], c_void_p, "handle")),
        COMMETHOD([], HRESULT, "GetService", (["in"], POINTER(GUID), "iid"), (["out"], POINTER(POINTER(IUnknown)), "obj")),
    ]


class IMMDevice(IUnknown):
    _iid_ = GUID("{D666063F-1587-4E43-81F1-B948E807363F}")
    _methods_ = [
        COMMETHOD([], HRESULT, "Activate", (["in"], POINTER(GUID), "iid"), (["in"], DWORD, "ctx"),
                  (["in"], c_void_p, "params"), (["out"], POINTER(POINTER(IUnknown)), "obj")),
    ]


class IMMDeviceEnumerator(IUnknown):
    _iid_ = GUID("{A95664D2-9614-4F35-A746-DE8DB63617E6}")
    _methods_ = [
        COMMETHOD([], HRESULT, "EnumAudioEndpoints", (["in"], DWORD, "flow"), (["in"], DWORD, "mask"),
                  (["out"], POINTER(c_void_p), "devices")),
        COMMETHOD([], HRESULT, "GetDefaultAudioEndpoint", (["in"], DWORD, "flow"), (["in"], DWORD, "role"),
                  (["out"], POINTER(POINTER(IMMDevice)), "device")),
    ]


def sample_format(fmt):
    """WAVEFORMATEX → ffmpeg 的原始取樣格式名稱（f32le、s16le…）"""
    is_float = fmt.wFormatTag == WAVE_FORMAT_IEEE_FLOAT
    if fmt.wFormatTag == WAVE_FORMAT_EXTENSIBLE:
        ext = ctypes.cast(ctypes.pointer(fmt), POINTER(WAVEFORMATEXTENSIBLE)).contents
        is_float = ext.SubFormat == KSDATAFORMAT_SUBTYPE_IEEE_FLOAT
    bits = fmt.wBitsPerSample
    if is_float:
        return "f32le" if bits == 32 else "f64le"
    return {16: "s16le", 24: "s24le", 32: "s32le"}[bits]


class LoopbackRecorder:
    """start(path) 開始把喇叭的聲音寫進 path（原始取樣），stop() 結束。
    沒聲音時 Windows 不給資料，這裡照時間補靜音，聲音才不會跟畫面越差越遠。"""

    def __init__(self):
        self._thread = None
        self._stop = threading.Event()
        self._ready = threading.Event()
        self.error = None
        self.started_at = None  # time.time()，用來跟畫面對齊
        self.format = None      # (ffmpeg 取樣格式, 取樣率, 聲道數)

    def start(self, path, timeout=3):
        self._stop.clear()
        self._ready.clear()
        self.error = None
        self._thread = threading.Thread(target=self._run, args=(path,), daemon=True)
        self._thread.start()
        if not self._ready.wait(timeout):
            # 逾時也要叫背景停：不然它晚一點開好裝置會照樣一直錄，暫存檔每小時長 1.4 GB 又刪不掉（踩坑 38）
            self._stop.set()
            raise RuntimeError("錄音啟動逾時")
        if self.error:
            self._stop.set()
            raise RuntimeError(self.error)

    def stop(self):
        self._stop.set()
        if self._thread:
            self._thread.join(5)
        self._thread = None

    def _run(self, path):
        comtypes.CoInitializeEx(comtypes.COINIT_MULTITHREADED)
        try:
            enum = comtypes.CoCreateInstance(CLSID_MMDeviceEnumerator, IMMDeviceEnumerator, comtypes.CLSCTX_ALL)
            device = enum.GetDefaultAudioEndpoint(E_RENDER, E_CONSOLE)
            client = device.Activate(ctypes.byref(IAudioClient._iid_), comtypes.CLSCTX_ALL, None).QueryInterface(IAudioClient)
            fmt = client.GetMixFormat().contents
            rate, channels, block = fmt.nSamplesPerSec, fmt.nChannels, fmt.nBlockAlign
            self.format = (sample_format(fmt), rate, channels)
            client.Initialize(AUDCLNT_SHAREMODE_SHARED, AUDCLNT_STREAMFLAGS_LOOPBACK, 10_000_000, 0,
                              ctypes.byref(fmt), None)
            capture = client.GetService(ctypes.byref(IAudioCaptureClient._iid_)).QueryInterface(IAudioCaptureClient)
            if self._stop.is_set():  # 開裝置時已經逾時被放棄：不要再開檔案，留下沒人收的暫存檔
                return
            with open(path, "wb") as out:
                client.Start()
                self.started_at = time.time()
                t0, written = time.perf_counter(), 0
                self._ready.set()
                while not self._stop.is_set():
                    time.sleep(0.01)
                    got = False
                    while capture.GetNextPacketSize():
                        data, frames, flags, _, _ = capture.GetBuffer()
                        n = frames * block
                        out.write(b"\0" * n if flags & AUDCLNT_BUFFERFLAGS_SILENT or not data
                                  else ctypes.string_at(data, n))
                        capture.ReleaseBuffer(frames)
                        written += frames
                        got = True
                    gap = int((time.perf_counter() - t0) * rate) - written
                    if not got and gap > rate // 20:  # 超過 50 毫秒沒資料＝沒在播聲音，補靜音
                        out.write(b"\0" * (gap * block))
                        written += gap
                client.Stop()
        except Exception as ex:
            self.error = f"錄音失敗：{ex}"
            self._ready.set()
        finally:
            comtypes.CoUninitialize()
