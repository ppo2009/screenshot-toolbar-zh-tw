"""自動上傳、自動更新（董事長 2026-12-10：先說上傳到 Google 雲端，同日改成「上傳到我的 GitHub，之後都從那邊上下傳、更新」）。

放在公開的 GitHub 儲存庫 ppo2009/screenshot-toolbar-zh-tw（董事長選公開、只傳今天的乾淨版本）。

- 發布（開發這台，有 .git，本機設定.json「自動發布」= true）：提交後 .githooks/post-commit 叫
  `python 自動更新.py 發布`。提交前已經跑過全部測試，沒過就不會有這次提交。
  做法：拿 HEAD 的檔案，拿掉 EXCLUDE（內部文件、OBS 密碼、平板相關），留下公開版自己的 README、LICENSE，
  加一個 發布版本.json，接在公開版最新一筆後面做成一筆新提交推上去。內部版的歷史不會被推上去，
  所以以前提交過的 OBS 密碼也不會外流。推送用 gh 的登入，不跳視窗。
- 更新（其他電腦，沒有 .git）：工具列每 30 分鐘問一次 GitHub 公開版最新一筆，讀它的 發布版本.json；
  比這台新就在背景下載那一筆的 zip、檢查路徑安全、版本一致，解到暫存資料夾；等工具列閒著才換檔：
  先把要被蓋掉的檔備份到 _舊版\\<舊版本>\\，換到一半出錯就整批還原；換好後重開工具列。不會退回舊版。
  公開儲存庫不用登入就能下載。
- 回復：`python 自動更新.py 回復` 把最近一次備份放回去。
開發這台（有 .git）永遠不自動換檔，免得蓋掉還沒提交的修改。
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import urllib.parse
import urllib.request
import zipfile
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from 工具紀錄 import log  # noqa: E402

REPO = "ppo2009/screenshot-toolbar-zh-tw"
REPO_URL = f"https://github.com/{REPO}.git"
RELEASE_FILE = "發布版本.json"
LOCAL_VERSION_FILE = "版本.json"
BACKUP_DIR = "_舊版"
# 不放上公開版的檔（2026-11-15 第一次公開時董事長同意的範圍）：內部工作紀錄、AI 規則、.claude（含客戶專案設定）、
# OBS 遙控密碼、平板相關
EXCLUDE = (".claude", "CLAUDE.md", "AGENTS.md", "截圖工具狀態.md", "obs設定.json",
           "analysis_proxy.py", "啟動分析代理.bat", "sync_skills_to_tablet.ps1", "平板助手看守.ps1",
           "平板助手看守_launcher.vbs", "平板打字工具.pyw", "tests/test_analysis_proxy_63.py")
KEEP_FROM_PUBLIC = ("README.md", "LICENSE")  # 公開版自己的檔，內部版沒有，發布時留著
REQUIRED = ("截圖.pyw", "工具列.py")
MAX_ZIP_BYTES = 100 * 1024 * 1024
CHECK_EVERY_MS = 30 * 60 * 1000
FIRST_CHECK_MS = 60 * 1000
NO_WINDOW = 0x08000000  # CREATE_NO_WINDOW：背景跑 git 不跳黑窗
PUBLIC_REF = "refs/remotes/public-release/main"


class UpdateError(Exception):
    pass


def _git(repo, *args, env=None, input=None):
    try:
        return subprocess.run(["git", "-c", "core.quotepath=off", *args], cwd=repo, capture_output=True, check=True,
                              creationflags=NO_WINDOW, env=env, input=input).stdout
    except subprocess.CalledProcessError as ex:
        sub = next(a for i, a in enumerate(args) if a != "-c" and (i == 0 or args[i - 1] != "-c"))
        raise UpdateError(f"git {sub} 失敗：{ex.stderr.decode('utf-8', 'replace').strip()}") from ex


def version_name(commit_time, sha):
    """版本名照時間排序：20261210-153000-abc1234"""
    return f"{datetime.fromtimestamp(commit_time):%Y%m%d-%H%M%S}-{sha[:7]}"


def _write_json_atomic(path, data):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


def read_json(path):
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else None
    except (OSError, ValueError):
        return None


def _parse_release(raw):
    try:
        data = json.loads(raw.decode("utf-8") if isinstance(raw, bytes) else raw)
    except (ValueError, UnicodeDecodeError):
        return None
    if not isinstance(data, dict) or not isinstance(data.get("版本"), str) or not data["版本"]:
        return None
    return data


# --- 發布（開發這台） -------------------------------------------------------------------------

# 推送用 gh 的登入（不用 Windows 認證管理員，它沒存過帳密時會跳登入視窗）；也不准問帳密
_PUSH_CFG = ("-c", "credential.helper=", "-c", "credential.helper=!gh auth git-credential")


def publish(repo, remote=REPO_URL, now=None):
    """把 HEAD（拿掉 EXCLUDE）接在公開版後面推上去，回傳版本名；這個提交已經發布過就回傳 None"""
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "GCM_INTERACTIVE": "never"}
    sha, ctime = _git(repo, "log", "-1", "--format=%H %ct").decode().split()
    version = version_name(int(ctime), sha)
    _git(repo, *_PUSH_CFG, "fetch", "-q", remote, f"+main:{PUBLIC_REF}", env=env)
    parent = _git(repo, "rev-parse", PUBLIC_REF).decode().strip()
    old = _parse_release(subprocess.run(["git", "show", f"{parent}:{RELEASE_FILE}"], cwd=repo, capture_output=True,
                                        creationflags=NO_WINDOW).stdout)
    if old and old.get("提交") == sha:
        return None
    index = tempfile.mktemp(prefix="發布索引_")
    ienv = {**env, "GIT_INDEX_FILE": index}
    try:
        _git(repo, "read-tree", "HEAD", env=ienv)
        _git(repo, "rm", "--cached", "-r", "-q", "--ignore-unmatch", "--", *EXCLUDE, env=ienv)
        keep = _git(repo, "ls-tree", parent, "--", *KEEP_FROM_PUBLIC)
        if keep:
            _git(repo, "update-index", "--index-info", env=ienv, input=keep)
        info = {"版本": version, "提交": sha,
                "發布時間": (now or datetime.now()).strftime("%Y-%m-%d %H:%M:%S")}
        blob = _git(repo, "hash-object", "-w", "--stdin",
                    input=json.dumps(info, ensure_ascii=False, indent=1).encode("utf-8")).decode().strip()
        _git(repo, "update-index", "--add", "--cacheinfo", f"100644,{blob},{RELEASE_FILE}", env=ienv)
        tree = _git(repo, "write-tree", env=ienv).decode().strip()
    finally:
        if os.path.exists(index):
            os.remove(index)
    # 作者沿用公開版的身分（GitHub 提供的不公開信箱），不帶出這台的 git 設定
    name, email = _git(repo, "log", "-1", "--format=%an%n%ae", parent).decode().splitlines()[:2]
    cenv = {**env, "GIT_AUTHOR_NAME": name, "GIT_AUTHOR_EMAIL": email,
            "GIT_COMMITTER_NAME": name, "GIT_COMMITTER_EMAIL": email}
    commit = _git(repo, "commit-tree", tree, "-p", parent, "-m", f"更新：{version}", env=cenv).decode().strip()
    _git(repo, *_PUSH_CFG, "push", "-q", remote, f"{commit}:refs/heads/main", env=env)
    _git(repo, "update-ref", PUBLIC_REF, commit)
    return version


# --- 更新（其他電腦） -------------------------------------------------------------------------

def _http_get(url, limit=MAX_ZIP_BYTES):
    req = urllib.request.Request(url, headers={"User-Agent": "screenshot-toolbar-updater",
                                               "Accept": "application/vnd.github.sha"})
    with urllib.request.urlopen(req, timeout=60) as r:
        data = r.read(limit + 1)
    if len(data) > limit:
        raise UpdateError("下載的檔案大得不正常，不更新")
    return data


def is_dev_copy(install_dir):
    return os.path.exists(os.path.join(install_dir, ".git"))


def local_version(install_dir):
    data = read_json(os.path.join(install_dir, LOCAL_VERSION_FILE)) or {}
    return data.get("版本", "")


def latest_release(fetch=_http_get):
    """公開版最新一筆：回傳 {版本, 提交, 公開提交}；讀不到就 None"""
    pub = fetch(f"https://api.github.com/repos/{REPO}/commits/main").decode("ascii", "replace").strip()
    if len(pub) != 40 or any(c not in "0123456789abcdef" for c in pub):
        return None
    # 網址只能放英數：中文檔名要先編碼，不然送出時就出錯（實測踩到，假的 GitHub 測試一開始沒擋）
    info = _parse_release(fetch(f"https://raw.githubusercontent.com/{REPO}/{pub}/{urllib.parse.quote(RELEASE_FILE)}"))
    if not info:
        return None
    return {**info, "公開提交": pub}


def newer_release(install_dir, fetch=_http_get):
    """有比這台新的版本就回傳；沒有、讀不到、開發這台都回傳 None。不會退回舊版"""
    if is_dev_copy(install_dir):
        return None
    rel = latest_release(fetch)
    return rel if rel and rel["版本"] > local_version(install_dir) else None


def _safe_members(zf):
    names = []
    for n in zf.namelist():
        parts = n.replace("\\", "/").split("/")
        if n.startswith(("/", "\\")) or ":" in n or ".." in parts:
            raise UpdateError(f"更新包裡有不安全的路徑：{n}")
        if not n.endswith("/"):
            names.append(n)
    return names


def prepare(release, fetch=_http_get, staging_root=None):
    """下載那一筆的 zip、檢查、解開（拿掉 GitHub 加的最上層資料夾）。回傳解好的資料夾"""
    stage = tempfile.mkdtemp(prefix="截圖工具更新_", dir=staging_root)
    zpath = os.path.join(stage, "update.zip")
    with open(zpath, "wb") as f:
        f.write(fetch(f"https://codeload.github.com/{REPO}/zip/{release['公開提交']}"))
    out = os.path.join(stage, "files")
    try:
        zf = zipfile.ZipFile(zpath)
    except zipfile.BadZipFile as ex:
        raise UpdateError(f"更新包壞掉（可能沒下載完）：{ex}") from ex
    with zf:
        names = _safe_members(zf)
        tops = {n.split("/", 1)[0] for n in names}
        if len(tops) != 1 or any("/" not in n for n in names):
            raise UpdateError("更新包的資料夾結構不對")
        prefix = tops.pop() + "/"
        rels = {n[len(prefix):]: n for n in names}
        if not all(r in rels for r in REQUIRED):
            raise UpdateError("更新包裡沒有工具列主程式，不像是截圖工具")
        inside = _parse_release(zf.read(rels[RELEASE_FILE])) if RELEASE_FILE in rels else None
        if not inside or inside["版本"] != release["版本"]:
            raise UpdateError("更新包的版本跟清單對不上，下一輪再試")
        for rel, n in rels.items():
            dst = os.path.join(out, rel)
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            with zf.open(n) as src, open(dst, "wb") as f:
                shutil.copyfileobj(src, f)
    return out


def apply_update(staged, install_dir, manifest):
    """換檔：先備份要被蓋掉的檔，出錯就整批還原。只新增、覆蓋，不刪這台的任何檔（紀錄、設定都留著）"""
    old_version = local_version(install_dir) or "未記錄"
    backup = os.path.join(install_dir, BACKUP_DIR, f"{old_version}_{datetime.now():%Y%m%d-%H%M%S}")
    files = []
    for root, _, names in os.walk(staged):
        for n in names:
            files.append(os.path.relpath(os.path.join(root, n), staged))
    done = []
    try:
        for rel in files:
            dst = os.path.join(install_dir, rel)
            if os.path.exists(dst):
                os.makedirs(os.path.dirname(os.path.join(backup, rel)), exist_ok=True)
                shutil.copy2(dst, os.path.join(backup, rel))
            done.append((rel, os.path.exists(dst)))
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            shutil.copy2(os.path.join(staged, rel), dst)
    except OSError as ex:
        _restore(backup, install_dir, done)
        raise UpdateError(f"換檔到一半失敗，已還原舊版：{ex}") from ex
    _write_json_atomic(os.path.join(install_dir, LOCAL_VERSION_FILE),
                       {"版本": manifest["版本"], "提交": manifest.get("提交", ""),
                        "更新時間": datetime.now().strftime("%Y-%m-%d %H:%M:%S"), "備份": backup})
    return backup


def _restore(backup, install_dir, done):
    """把這次已經換掉的檔放回去；原本沒有的新檔移到 _待刪（不刪檔）"""
    for rel, existed in reversed(done):
        dst = os.path.join(install_dir, rel)
        try:
            if existed:
                shutil.copy2(os.path.join(backup, rel), dst)
            elif os.path.exists(dst):
                trash = os.path.join(install_dir, "_待刪", rel)
                os.makedirs(os.path.dirname(trash), exist_ok=True)
                os.replace(dst, trash)
        except OSError as ex:
            log(f"還原 {rel} 失敗：{ex!r}")


def rollback(install_dir):
    """把最近一次更新前的備份放回去；回傳放回的是哪一份"""
    info = read_json(os.path.join(install_dir, LOCAL_VERSION_FILE)) or {}
    backup = info.get("備份")
    if not backup or not os.path.isdir(backup):
        raise UpdateError("找不到上次更新前的備份")
    for root, _, names in os.walk(backup):
        for n in names:
            src = os.path.join(root, n)
            dst = os.path.join(install_dir, os.path.relpath(src, backup))
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            shutil.copy2(src, dst)
    old = os.path.basename(backup).rsplit("_", 1)[0]
    _write_json_atomic(os.path.join(install_dir, LOCAL_VERSION_FILE),
                       {"版本": "" if old == "未記錄" else old, "回復自": info.get("版本", ""),
                        "更新時間": datetime.now().strftime("%Y-%m-%d %H:%M:%S")})
    return backup


def relaunch_toolbar(install_dir=HERE):
    """用 啟動截圖工具.pyw 的 launch_tool() 開新的工具列（新的會等舊的結束才接手）"""
    import importlib.util
    spec = importlib.util.spec_from_file_location("啟動截圖工具", os.path.join(install_dir, "啟動截圖工具.pyw"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    mod.launch_tool(os.path.join(install_dir, "截圖.pyw"))


def setting(key):
    import 本機設定
    return 本機設定.設定.get(key)


def main(argv):
    sys.stdout.reconfigure(encoding="utf-8")  # 導到管線時預設是 Big5（踩坑 75）
    cmd = argv[1] if len(argv) > 1 else ""
    try:
        if cmd == "發布":
            if not setting("自動發布"):
                print("本機設定.json 的「自動發布」沒打開，這台不上傳")
                return 0
            v = publish(HERE)
            print(f"已上傳新版本 {v} 到 GitHub" if v else "這一版已經上傳過")
            if v:
                log(f"自動更新：已上傳新版本 {v} 到 GitHub")
        elif cmd == "回復":
            print(f"已放回更新前的備份：{rollback(HERE)}，請重開工具列")
        else:
            print("用法：python 自動更新.py 發布｜回復")
            return 2
    except (UpdateError, OSError) as ex:
        print(f"沒做成：{ex}")
        log(f"自動更新「{cmd}」沒做成：{ex!r}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
