param([switch]$DependenciesOnly)

# 截圖工具安裝程式：由「安裝.bat」呼叫
# 1. 把套件裝進旁邊的 lib 資料夾  2. 檢查錄影用的 ffmpeg  3. 設定開機自動啟動  4. 啟動工具
$ErrorActionPreference = 'Stop'
$here = $PSScriptRoot
$utf8 = New-Object System.Text.UTF8Encoding $false
function Say($text, $color = 'White') { Write-Host $text -ForegroundColor $color }

Say "=== 截圖工具 安裝 ===" Cyan

# 先關掉正在執行的工具列，否則 lib 裡的套件檔會被鎖住
function Stop-Toolbar {
    Get-CimInstance Win32_Process -Filter "Name='pythonw.exe'" |
        Where-Object { $_.CommandLine -like '*截圖.pyw*' -or $_.CommandLine -like '*文字修正.pyw*' } |
        ForEach-Object { Stop-Process -Id $_.ProcessId -Force }
}
# --- 1. Python 與套件 -------------------------------------------------------
$python = Get-Command python -ErrorAction SilentlyContinue
if (-not $python -or $python.Source -like '*WindowsApps*') {
    Say "找不到 Python。請先到 https://www.python.org/downloads/ 安裝（安裝時勾選 Add python.exe to PATH），再重新執行 安裝.bat" Red
    exit 1
}
$pythonw = Join-Path (Split-Path $python.Source) 'pythonw.exe'
Say "[1/4] 安裝套件到 lib 資料夾…"
. (Join-Path $here 'install-dependencies.ps1')
try {
    $dependencyResult = Initialize-ScreenshotDependencies -PythonPath $python.Source -Root $here
} catch {
    Say "套件準備失敗：$($_.Exception.Message)" Red
    exit 1
}
if ($dependencyResult.Status -eq 'reused') {
    Say "      現有套件可正常載入，直接沿用，不重新安裝。"
} else {
    Say "      新套件已驗證，原有套件保留於：$($dependencyResult.BackupPath)"
}
if ($DependenciesOnly) { exit 0 }

# --- 2. ffmpeg（錄影用）---------------------------------------------------
$ffmpegExe = Join-Path $here 'bin\ffmpeg.exe'
if (Test-Path $ffmpegExe) {
    Say "[2/4] 找到 bin\ffmpeg.exe，可以錄影。"
} else {
    Say "[2/4] 沒有 bin\ffmpeg.exe：截圖、截字都能用，錄影要先到 https://www.gyan.dev/ffmpeg/builds/ 下載 ffmpeg，把 ffmpeg.exe 放進 bin 資料夾。" Yellow
}

# --- 3. 開機自動啟動 --------------------------------------------------------
Say "[3/4] 設定開機自動啟動…"
$startupDir = [Environment]::GetFolderPath('Startup')
$shell = New-Object -ComObject WScript.Shell

$script = Join-Path $here '啟動截圖工具.pyw'
$lnk = $shell.CreateShortcut((Join-Path $startupDir '截圖.lnk'))
$lnk.TargetPath = $pythonw; $lnk.Arguments = "`"$script`""; $lnk.WorkingDirectory = $here; $lnk.Save()


# --- 4. 啟動 ----------------------------------------------------------------
Say "[4/4] 啟動截圖工具列（文字修正已經併在裡面）…"
Stop-Toolbar
Start-Process $pythonw -ArgumentList "`"$(Join-Path $here '啟動截圖工具.pyw')`"" -WorkingDirectory $here

Say ""
Say "完成！工具列在螢幕右下角。" Green
Say "  截圖：Ctrl+Shift+S 框選　Ctrl+Shift+A 全螢幕　Ctrl+Shift+R 錄影" Green
Say "  原地潤稿：Ctrl+Alt+R 潤稿　Ctrl+Alt+E 改錯字　Ctrl+Alt+F 改寫正式（要 API 金鑰）" Green
