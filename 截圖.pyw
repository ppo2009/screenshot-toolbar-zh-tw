"""截圖工具列的啟動入口：雙擊、排程、啟動截圖工具.pyw 的 launch_tool() 都開這支。
程式本體在旁邊的 工具列.py（2026-11-15 搬過去，保哥建議第 5 條）；這裡只呼叫 工具列.main()，不放任何邏輯。
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import 工具列  # noqa: E402

if __name__ == "__main__":
    工具列.main()
