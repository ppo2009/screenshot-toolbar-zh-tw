"""把子程序的壽命綁在工具列身上：工具列不管怎麼結束（當機、被關、被強制結束），子程序都跟著結束。

拿到的代號（job）要在子程序該結束時用 release_job 還掉：不還的話要等工具列結束才還，錄影每錄一支、
打字校對模型每關一次都多留一個（2026-12-02 實測開關 20 次多 20 個）。還代號＝子程序跟著結束，所以只能在它該結束時還。"""
import ctypes
from ctypes import wintypes


class _ExtendedLimits(ctypes.Structure):
    _fields_ = [("per_process_time", ctypes.c_int64), ("per_job_time", ctypes.c_int64),
                ("limit_flags", wintypes.DWORD), ("working_min", ctypes.c_size_t), ("working_max", ctypes.c_size_t),
                ("active_limit", wintypes.DWORD), ("affinity", ctypes.c_size_t), ("priority", wintypes.DWORD),
                ("scheduling", wintypes.DWORD), ("io", ctypes.c_uint64 * 6), ("process_memory", ctypes.c_size_t),
                ("job_memory", ctypes.c_size_t), ("peak_process", ctypes.c_size_t), ("peak_job", ctypes.c_size_t)]


def _kernel():
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateJobObjectW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p]
    kernel.CreateJobObjectW.restype = wintypes.HANDLE
    kernel.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
    kernel.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    return kernel


def tie_to_parent(proc):
    """回傳的代號要留著，子程序結束後用 release_job 還；綁不上回傳 None（剛建的也已還掉），子程序照常執行"""
    handle = getattr(proc, "_handle", None)
    if handle is None:
        return None
    kernel = _kernel()
    job = kernel.CreateJobObjectW(None, None)
    if not job:
        return None
    limits = _ExtendedLimits(limit_flags=0x2000)  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    if (kernel.SetInformationJobObject(job, 9, ctypes.byref(limits), ctypes.sizeof(limits))
            and kernel.AssignProcessToJobObject(job, int(handle))):
        return job
    kernel.CloseHandle(job)
    return None


def release_job(job):
    """還掉 tie_to_parent 給的代號；子程序如果還在會跟著結束。None 什麼都不做"""
    if job:
        _kernel().CloseHandle(job)
