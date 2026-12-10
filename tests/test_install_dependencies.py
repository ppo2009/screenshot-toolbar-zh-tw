import json
import subprocess
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.integration  # 整個檔都會碰真的 Windows（保哥建議第 4 條）


PROJECT = Path(__file__).resolve().parents[1]
DEPENDENCY_SCRIPT = PROJECT / "install-dependencies.ps1"


def run_dependency_script(root, actions):
    escaped_script = str(DEPENDENCY_SCRIPT).replace("'", "''")
    escaped_root = str(root).replace("'", "''")
    command = (
        "$ErrorActionPreference = 'Stop'; "
        "[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false); "
        f"if (Test-Path -LiteralPath '{escaped_script}') {{ . '{escaped_script}' }}; "
        f"$testRoot = '{escaped_root}'; " + actions
    )
    return subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", command],
        capture_output=True, encoding="utf-8", errors="replace", timeout=30)


def test_valid_dependencies_are_reused_without_installation(tmp_path):
    library = tmp_path / "lib"
    library.mkdir()
    marker = library / "keep.txt"
    marker.write_text("original", encoding="utf-8")
    result = run_dependency_script(tmp_path, """
function Test-ScreenshotDependencies { param($PythonPath, $LibraryPath) return $true }
function Invoke-ScreenshotDependencyInstall { param($PythonPath, $TargetPath) throw '不應重新安裝' }
$result = Initialize-ScreenshotDependencies -PythonPath 'unused' -Root $testRoot
$result | ConvertTo-Json -Compress
""")

    assert result.returncode == 0, result.stdout + result.stderr
    assert json.loads(result.stdout.strip().splitlines()[-1])["Status"] == "reused"
    assert marker.read_text(encoding="utf-8") == "original"
    assert not (tmp_path / "_備份").exists()


def test_actual_dependency_probe_accepts_existing_local_packages(tmp_path):
    python_path = sys.executable.replace("'", "''")
    library_path = str(PROJECT / "lib").replace("'", "''")
    result = run_dependency_script(tmp_path, f"""
$ready = Test-ScreenshotDependencies -PythonPath '{python_path}' -LibraryPath '{library_path}'
if (-not $ready) {{ throw '既有套件無法載入' }}
""")
    assert result.returncode == 0, result.stdout + result.stderr


def test_broken_local_packages_return_false_without_aborting(tmp_path):
    (tmp_path / "lib").mkdir()
    python_path = sys.executable.replace("'", "''")
    result = run_dependency_script(tmp_path, f"""
$ready = Test-ScreenshotDependencies -PythonPath '{python_path}' -LibraryPath (Join-Path $testRoot 'lib')
if ($ready) {{ throw '不完整套件不能判定為可用' }}
Write-Output 'probe-completed'
""")
    assert result.returncode == 0, result.stdout + result.stderr
    assert "probe-completed" in result.stdout


def test_replacement_preserves_readonly_old_packages(tmp_path):
    library = tmp_path / "lib"
    cache = library / "obsws_python" / "__pycache__"
    cache.mkdir(parents=True)
    (library / "keep.txt").write_text("original", encoding="utf-8")
    result = run_dependency_script(tmp_path, r"""
[IO.File]::SetAttributes((Join-Path $testRoot 'lib\obsws_python\__pycache__'), [IO.FileAttributes]::ReadOnly -bor [IO.FileAttributes]::Directory)
function Test-ScreenshotDependencies {
    param($PythonPath, $LibraryPath)
    return (Test-Path -LiteralPath (Join-Path $LibraryPath 'ready.marker'))
}
function Invoke-ScreenshotDependencyInstall {
    param($PythonPath, $TargetPath)
    [IO.File]::WriteAllText((Join-Path $TargetPath 'ready.marker'), 'ready')
}
$result = Initialize-ScreenshotDependencies -PythonPath 'unused' -Root $testRoot
$result | ConvertTo-Json -Compress
""")
    assert result.returncode == 0, result.stdout + result.stderr
    payload = json.loads(result.stdout.strip().splitlines()[-1])
    assert payload["Status"] == "installed"
    assert (library / "ready.marker").read_text() == "ready"
    backup = Path(payload["BackupPath"])
    assert (backup / "keep.txt").read_text(encoding="utf-8") == "original"
    assert (backup / "obsws_python" / "__pycache__").is_dir()


@pytest.mark.parametrize("failure", ["install", "verify", "activate"])
def test_failed_replacement_keeps_original_dependencies(tmp_path, failure):
    library = tmp_path / "lib"
    library.mkdir()
    (library / "keep.txt").write_text("original", encoding="utf-8")
    actions = """
function Test-ScreenshotDependencies {
    param($PythonPath, $LibraryPath)
    return (Test-Path -LiteralPath (Join-Path $LibraryPath 'ready.marker'))
}
function Invoke-ScreenshotDependencyInstall {
    param($PythonPath, $TargetPath)
    [IO.File]::WriteAllText((Join-Path $TargetPath 'ready.marker'), 'ready')
}
"""
    if failure == "install":
        actions += """
function Invoke-ScreenshotDependencyInstall { param($PythonPath, $TargetPath) throw '模擬安裝失敗' }
"""
    elif failure == "verify":
        actions += """
function Test-ScreenshotDependencies { param($PythonPath, $LibraryPath) return $false }
"""
    else:
        actions += r"""
function Move-Item {
    param($LiteralPath, $Destination, $ErrorAction)
    if ([IO.Path]::GetFileName($LiteralPath) -eq '候選套件') { throw '模擬切換失敗' }
    Microsoft.PowerShell.Management\Move-Item -LiteralPath $LiteralPath -Destination $Destination -ErrorAction Stop
}
"""
    actions += "Initialize-ScreenshotDependencies -PythonPath 'unused' -Root $testRoot"
    result = run_dependency_script(tmp_path, actions)

    assert result.returncode != 0
    assert (library / "keep.txt").read_text(encoding="utf-8") == "original"
    assert not (library / "ready.marker").exists()

def test_install_uses_pinned_requirements_file(tmp_path):
    """保哥建議第 7 條：照 requirements.txt 固定的版本裝，不裝最新版"""
    result = run_dependency_script(tmp_path, """
function fakepy { $global:got = $args; $global:LASTEXITCODE = 0 }
Invoke-ScreenshotDependencyInstall -PythonPath 'fakepy' -TargetPath (Join-Path $testRoot 'x')
$global:got -join '|'
""")
    assert result.returncode == 0, result.stdout + result.stderr
    args = result.stdout.strip().splitlines()[-1].split("|")
    assert "-r" in args and Path(args[args.index("-r") + 1]) == PROJECT / "requirements.txt"
    assert not {"pillow", "obsws-python", "comtypes"} & set(args), "不能再直接寫套件名稱（會裝到最新版）"


def _pins(name):
    pins = {}
    for line in (PROJECT / name).read_text(encoding="utf-8").splitlines():
        line = line.split("#")[0].strip()
        if line:
            pkg, sep, version = line.partition("==")
            assert sep and version, f"{name} 沒有固定版本：{line}"
            pins[pkg.strip().lower().replace("_", "-")] = version.strip()
    return pins


def test_requirements_pin_what_lib_actually_has():
    """固定的版本要跟 lib 裡現在裝的一樣：不然重灌會裝到跟現在不同的版本"""
    pins = _pins("requirements.txt")
    assert set(pins) == {"pillow", "obsws-python", "websocket-client", "comtypes"}
    lib = PROJECT / "lib"
    if not lib.is_dir():
        pytest.skip("這台還沒裝 lib")
    installed = {}
    for info in lib.glob("*.dist-info"):
        pkg, _, version = info.name[:-len(".dist-info")].rpartition("-")
        installed[pkg.lower().replace("_", "-")] = version
    assert {k: installed.get(k) for k in pins} == pins


def test_dev_requirements_are_pinned():
    assert {"pytest", "ruff"} <= set(_pins("requirements-dev.txt"))