"""截圖工具健檢：只讀，不開視窗、不改檔。`python 健檢.py`，最後一行 PASS／FAIL。

2026-12-08 起從驗收技能裡的一段範例搬成正式程式：原本那段還在查 10/30 就拿掉的 OBS 套件，
沒查錄影真的要用的 comtypes、本機設定的路徑、開機排程和工具列有沒有活著。"""
import json
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "lib")]

LIB_PACKAGES = ("PIL", "comtypes")  # launch_tool 開的工具列讀不到使用者的套件資料夾，一定要在 lib 裡
FILES = ("截圖.pyw", "工具列.py", "啟動截圖工具.pyw", "文字修正.pyw", "修正詞庫.json")
TASK_NAME = "截圖工具列_登入啟動"
SWITCHES = ("自動發布",)  # 是／否的開關，不是路徑
CREATED_ON_FIRST_USE = ("AI花費帳本",)  # 第一次用才建立，沒有不算錯
BEAT_FRESH_SECONDS = 120  # 心跳每 60 秒寫一次


def run_checks(here=HERE, settings=None, find_ffmpeg=None, run=subprocess.run, now=time.time):
    """回傳 [(項目, 狀態, 說明)]；狀態是 OK、FAIL，或 SKIP（這台沒這個功能、第一次用才建）"""
    out = []
    for pkg in LIB_PACKAGES:
        ok = os.path.isfile(os.path.join(here, "lib", pkg, "__init__.py"))
        out.append((f"lib 裡有 {pkg}", "OK" if ok else "FAIL", ""))
    for name in FILES:
        out.append((f"檔案 {name}", "OK" if os.path.exists(os.path.join(here, name)) else "FAIL", ""))
    if settings is None:
        import 本機設定
        settings = 本機設定.設定
    for key, value in settings.items():
        if not value:
            out.append((f"本機設定「{key}」", "SKIP", "留空：這台沒有這個功能"))
        elif key in SWITCHES:
            out.append((f"本機設定「{key}」", "OK", "開" if value.strip() == "是" else "關（只有填「是」才算開）"))
        elif os.path.exists(value):
            out.append((f"本機設定「{key}」", "OK", ""))
        elif key in CREATED_ON_FIRST_USE:
            out.append((f"本機設定「{key}」", "SKIP", "還沒建立（第一次用才建）"))
        else:
            out.append((f"本機設定「{key}」", "FAIL", f"路徑不存在：{value}"))
    if find_ffmpeg is None:
        import 錄影
        find_ffmpeg = 錄影.find_ffmpeg
    ffmpeg = find_ffmpeg()
    out.append(("找得到 ffmpeg（錄影要用）", "OK" if ffmpeg else "FAIL", ffmpeg or ""))
    task = run(["schtasks", "/query", "/tn", TASK_NAME], capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW)
    out.append((f"開機排程「{TASK_NAME}」", "OK" if task.returncode == 0 else "FAIL", ""))
    out.append(_beat_check(os.path.join(here, "工具列心跳_截圖.json"), now()))
    return out


def _beat_check(path, now):
    try:
        with open(path, encoding="utf-8") as f:
            info = json.load(f)
    except (OSError, ValueError) as ex:
        return ("工具列活著", "FAIL", f"讀不到心跳檔：{ex!r}")
    if info.get("clean"):
        return ("工具列活著", "FAIL", f"工具列已經正常結束（{info.get('time')}）")
    if "ts" not in info:
        return ("工具列活著", "FAIL", "心跳檔是舊版的，重開工具列後再查")
    age = now - info["ts"]
    status = "OK" if age < BEAT_FRESH_SECONDS else "FAIL"
    return ("工具列活著", status, f"心跳 {int(age)} 秒前，記憶體 {info.get('mb')} MB")


def main():
    # 輸出一律 UTF-8：導到管線時 Windows 預設用 Big5，別的程式照 UTF-8 讀就解不開（12/08 實測：
    # 沒設 PYTHONIOENCODING 時「健檢」寫成 b'\xb0\xb7\xc0\xcb'，快速測試因此失敗）
    sys.stdout.reconfigure(encoding="utf-8")
    results = run_checks()
    for name, status, detail in results:
        print(f"{status:<4} {name}{('：' + detail) if detail else ''}")
    ok = all(status != "FAIL" for _, status, _ in results)
    print("健檢：", "PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
