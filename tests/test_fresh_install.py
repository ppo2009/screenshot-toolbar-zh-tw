"""踩坑 98：別台電腦從 GitHub 下載安裝，工具列開不起來。自己寫的 loopback_audio.py 放在 lib，
lib 不進版本紀錄、不上傳，安裝程式也只裝 pip 套件；開發這台有檔案，所以測試一直都過。
這裡只看「版本紀錄裡、而且會上傳的檔案」，跟別台電腦拿到的一樣。"""
import ast
import os
import re
import shutil
import subprocess
import sys

import pytest

HERE = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path[:0] = [HERE, os.path.join(HERE, "lib")]
import 自動更新 as up  # noqa: E402

pytestmark = pytest.mark.skipif(not os.path.exists(os.path.join(HERE, ".git")), reason="下載來的版本沒有版本紀錄可以比對")
PIP_NAMES = {"pillow": "PIL", "obsws-python": "obsws_python", "websocket-client": "websocket", "comtypes": "comtypes"}
# 別的環境才有、程式裡有先判斷的：字幕用另一個 Python，自己裝 faster-whisper
OTHER_PYTHON = {"faster_whisper"}


def released_files():
    out = subprocess.run(["git", "-c", "core.quotepath=off", "ls-files", "-z"], cwd=HERE, capture_output=True, check=True).stdout
    return [f for f in out.decode("utf-8").split("\0") if f and not any(f == e or f.startswith(e + "/") for e in up.EXCLUDE)]


def pip_packages():
    with open(os.path.join(HERE, "requirements.txt"), encoding="utf-8") as f:
        names = re.findall(r"^([A-Za-z0-9-]+)==", f.read(), re.M)
    return {PIP_NAMES[n] for n in names}


def test_every_import_is_shipped():
    """每個 import（包含函式裡面才載入的）都要是 Python 內建、requirements.txt 裝的，或一起上傳的檔"""
    files = [f for f in released_files() if f.endswith((".py", ".pyw")) and not f.startswith("tests/")]
    have = {os.path.splitext(f)[0] for f in files} | pip_packages() | OTHER_PYTHON | set(sys.stdlib_module_names)
    missing = []
    for name in files:
        with open(os.path.join(HERE, name), encoding="utf-8-sig") as f:
            tree = ast.parse(f.read())
        for node in ast.walk(tree):
            mods = [a.name for a in node.names] if isinstance(node, ast.Import) else \
                [node.module] if isinstance(node, ast.ImportFrom) and not node.level else []
            missing += [f"{name}:{node.lineno} import {m}" for m in mods if m.split(".")[0] not in have]
    assert missing == []


def test_lib_has_only_pip_packages():
    """lib 會整個被安裝程式換掉：自己寫的程式不能放進去"""
    lib = os.path.join(HERE, "lib")
    ours = [n for n in os.listdir(lib) if n.endswith((".py", ".pyw"))]
    assert ours == []


@pytest.mark.integration
def test_released_files_load_by_themselves(tmp_path):
    """真的只拿會上傳的檔案放到別的資料夾，用跟工具列一樣的條件（讀不到使用者的套件）載入一次"""
    for name in released_files():
        dst = tmp_path / name
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(os.path.join(HERE, name), dst)
    code = "import sys; sys.path[:0] = [sys.argv[1], sys.argv[2]]; import 工具列; print(工具列.錄影.loopback_audio.__file__)"
    r = subprocess.run([sys.executable, "-I", "-B", "-X", "utf8", "-c", code, str(tmp_path), os.path.join(HERE, "lib")],
                       capture_output=True, encoding="utf-8", cwd=tmp_path, timeout=60)
    assert r.returncode == 0, r.stderr
    assert os.path.dirname(r.stdout.strip()) == str(tmp_path)
