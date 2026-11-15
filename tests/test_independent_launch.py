import ctypes
import importlib.util
import json
import time
from ctypes import wintypes
from pathlib import Path

import pytest


PROJECT = Path(__file__).resolve().parents[1]


@pytest.mark.integration
def test_desktop_child_does_not_inherit_background_job(tmp_path):
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.GetCurrentProcess.restype = wintypes.HANDLE
    kernel.IsProcessInJob.argtypes = [wintypes.HANDLE, wintypes.HANDLE,
                                      ctypes.POINTER(wintypes.BOOL)]
    parent_in_job = wintypes.BOOL()
    assert kernel.IsProcessInJob(kernel.GetCurrentProcess(), None, ctypes.byref(parent_in_job))
    if not parent_in_job.value:
        pytest.skip("此驗收需要背景工作群組環境")
    launcher_path = PROJECT / "啟動截圖工具.pyw"
    if not launcher_path.is_file():
        pytest.fail("尚未提供能獨立啟動的桌面入口")
    spec = importlib.util.spec_from_file_location("independent_launcher", launcher_path)
    launcher = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(launcher)
    child_script = tmp_path / "child_probe.py"
    child_script.write_text("""
import ctypes
import json
from ctypes import wintypes
from pathlib import Path
kernel = ctypes.WinDLL('kernel32', use_last_error=True)
kernel.GetCurrentProcess.restype = wintypes.HANDLE
kernel.IsProcessInJob.argtypes = [wintypes.HANDLE, wintypes.HANDLE, ctypes.POINTER(wintypes.BOOL)]
in_job = wintypes.BOOL()
success = kernel.IsProcessInJob(kernel.GetCurrentProcess(), None, ctypes.byref(in_job))
Path(__file__).with_suffix('.json').write_text(json.dumps({'queried': bool(success), 'in_job': bool(in_job.value)}))
""", encoding="utf-8")

    process_id = launcher.launch_tool(child_script)

    assert process_id > 0
    deadline = time.monotonic() + 10
    while not child_script.with_suffix(".json").exists() and time.monotonic() < deadline:
        time.sleep(0.05)
    result = json.loads(child_script.with_suffix(".json").read_text())
    assert result == {"queried": True, "in_job": False}
