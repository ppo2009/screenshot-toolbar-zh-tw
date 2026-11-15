import base64
import ctypes
import json
import subprocess
import sys
from pathlib import Path


def launch_tool(script_path, python_path=None):
    script = Path(script_path).resolve(strict=True)
    executable = Path(python_path or Path(sys.executable).with_name("pythonw.exe")).resolve(strict=True)
    command_line = subprocess.list2cmdline([str(executable), str(script)]).replace("'", "''")
    directory = str(script.parent).replace("'", "''")
    command = (
        "$ErrorActionPreference = 'Stop'; "
        "$startup = New-CimInstance -ClassName Win32_ProcessStartup -ClientOnly "
        "-Property @{ShowWindow=[uint16]1}; "
        "$result = Invoke-CimMethod -ClassName Win32_Process -MethodName Create "
        f"-Arguments @{{CommandLine='{command_line}';CurrentDirectory='{directory}';"
        "ProcessStartupInformation=$startup}; "
        "if ($result.ReturnValue -ne 0) { throw '無法獨立啟動截圖工具' }; "
        "$result.ProcessId | ConvertTo-Json -Compress"
    )
    encoded = base64.b64encode(command.encode("utf-16-le")).decode("ascii")
    result = subprocess.run(
        ["powershell.exe", "-NoProfile", "-NonInteractive", "-EncodedCommand", encoded],
        stdin=subprocess.DEVNULL, capture_output=True, encoding="utf-8", errors="replace",
        creationflags=subprocess.CREATE_NO_WINDOW, timeout=20, check=True)
    return int(json.loads(result.stdout))


if __name__ == "__main__":
    try:
        launch_tool(Path(__file__).with_name("截圖.pyw"))
    except (OSError, subprocess.SubprocessError, ValueError):
        ctypes.windll.user32.MessageBoxW(
            None, "截圖工具無法啟動，請確認 Python 與工具資料夾仍在原位置。",
            "截圖工具", 0x10)
