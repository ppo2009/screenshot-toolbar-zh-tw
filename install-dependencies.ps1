function Test-ScreenshotDependencies {
    param([string]$PythonPath, [string]$LibraryPath)
    if (-not (Test-Path -LiteralPath $LibraryPath -PathType Container)) { return $false }
    $ErrorActionPreference = 'Continue'
    $probe = @'
import sys
from pathlib import Path
root = Path(sys.argv[1]).resolve()
sys.path.insert(0, str(root))
import PIL
import obsws_python
import websocket
import comtypes
from PIL import Image, ImageDraw, ImageGrab, ImageTk
for module in (PIL, obsws_python, websocket, comtypes):
    if not Path(module.__file__).resolve().is_relative_to(root):
        raise ImportError(module.__name__)
Image.new('RGB', (2, 2), 'white').resize((1, 1)).tobytes()
'@
    $probeOutput = & $PythonPath -B -c $probe $LibraryPath 2>&1
    return $LASTEXITCODE -eq 0
}

function Invoke-ScreenshotDependencyInstall {
    param([string]$PythonPath, [string]$TargetPath,
          [string]$RequirementsPath = (Join-Path $PSScriptRoot 'requirements.txt'))
    $ErrorActionPreference = 'Continue'
    # 照 requirements.txt 固定的版本裝，不裝最新版（保哥建議第 7 條）
    $installOutput = & $PythonPath -m pip install --quiet --disable-pip-version-check --target $TargetPath -r $RequirementsPath 2>&1
    if ($LASTEXITCODE -ne 0) {
        throw "套件下載或安裝失敗（代碼 $LASTEXITCODE），原有套件未變更。"
    }
}

function Initialize-ScreenshotDependencies {
    param([string]$PythonPath, [string]$Root)
    $libraryPath = Join-Path $Root 'lib'
    if (Test-ScreenshotDependencies -PythonPath $PythonPath -LibraryPath $libraryPath) {
        return [pscustomobject]@{ Status = 'reused'; LibraryPath = $libraryPath; BackupPath = $null }
    }
    $runName = '套件準備_' + (Get-Date -Format 'yyyyMMdd_HHmmss') + '_' + [guid]::NewGuid().ToString('N').Substring(0, 8)
    $runPath = Join-Path (Join-Path $Root '_備份') $runName
    $candidatePath = Join-Path $runPath '候選套件'
    $backupPath = Join-Path $runPath '原有套件'
    $null = New-Item -ItemType Directory -Path $candidatePath -Force
    Invoke-ScreenshotDependencyInstall -PythonPath $PythonPath -TargetPath $candidatePath
    if (-not (Test-ScreenshotDependencies -PythonPath $PythonPath -LibraryPath $candidatePath)) {
        throw '新套件無法載入，未替換原有套件；候選檔已保留供檢查。'
    }
    $hadLibrary = Test-Path -LiteralPath $libraryPath
    if ($hadLibrary) {
        try {
            Move-Item -LiteralPath $libraryPath -Destination $backupPath -ErrorAction Stop
        } catch {
            throw '無法保留原有套件，可能仍被使用；請先關閉截圖與文字修正工具，再執行安裝。'
        }
    }
    try {
        Move-Item -LiteralPath $candidatePath -Destination $libraryPath -ErrorAction Stop
    } catch {
        if ($hadLibrary) {
            Move-Item -LiteralPath $backupPath -Destination $libraryPath -ErrorAction Stop
        }
        throw '無法切換到新套件，已保留原有套件；請檢查使用狀態與資料夾權限。'
    }
    return [pscustomobject]@{ Status = 'installed'; LibraryPath = $libraryPath; BackupPath = $backupPath }
}
