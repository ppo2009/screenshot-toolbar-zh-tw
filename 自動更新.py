"""自動上傳、自動更新（董事長 2026-12-10：先說上傳到 Google 雲端，同日改成「上傳到我的 GitHub，之後都從那邊上下傳、更新」）。

放在公開的 GitHub 儲存庫 ppo2009/screenshot-toolbar-zh-tw（董事長選公開、只傳今天的乾淨版本）。

- 發布（開發這台，有 .git，本機設定.json「自動發布」填「是」）：提交後 .githooks/post-commit 叫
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
import fnmatch
import io
import json
import os
import re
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
# 每台自己的檔：更新包裡不准有，有就整包不裝（接收端自己擋，不只靠上傳端的 EXCLUDE）。比對最上層那一段
LOCAL_ONLY = (".env*", ".git", "本機設定.json", "修正詞庫.json", "toolbar_pos.json", LOCAL_VERSION_FILE, "AI花費帳本.csv",
              "AI用量.json", "重整紀錄.txt", "看守紀錄.txt", "打字校對紀錄.txt", "錯字學習狀態.json", "工具列黑盒子.txt",
              "工具列原生錯誤_*.txt", "工具列心跳_*.json", BACKUP_DIR, "_待刪", "_備份", "_封存", "lib", "bin")
MAX_ZIP_BYTES = 100 * 1024 * 1024
MAX_UNPACKED_BYTES = 300 * 1024 * 1024  # 現在整包約 1 MB
MAX_FILES = 5000
STAGE_PREFIX = "截圖工具更新_"
_VERSION = re.compile(r"\d{8}-\d{6}-[0-9a-f]{7,40}")
CHECK_EVERY_MS = 30 * 60 * 1000
FIRST_CHECK_MS = 60 * 1000
NO_WINDOW = 0x08000000  # CREATE_NO_WINDOW：背景跑 git 不跳黑窗
PUBLIC_REF = "refs/remotes/public-release/main"


class UpdateError(Exception):
    pass


def _git(repo, *args, env=None, input=None):
    try:
        return subprocess.run(["git", "-c", "core.quotepath=off", *args], cwd=repo, capture_output=True, check=True,
                              creationflags=NO_WINDOW, env=env, input=input, timeout=300).stdout
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as ex:
        sub = next(a for i, a in enumerate(args) if a != "-c" and (i == 0 or args[i - 1] != "-c"))
        if isinstance(ex, subprocess.TimeoutExpired):  # 網路卡住時不能讓 git commit 一直等
            raise UpdateError(f"git {sub} 超過 5 分鐘沒做完") from ex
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
    return data if isinstance(data, dict) and _is_version(data.get("版本")) else None


def _is_version(value):
    """版本名會拿來比大小、當資料夾名稱，格式不對就當沒有"""
    return isinstance(value, str) and bool(_VERSION.fullmatch(value))


def _is_local_only(rel):
    top = rel.split("/", 1)[0].lower()
    return any(fnmatch.fnmatchcase(top, pattern.lower()) for pattern in LOCAL_ONLY)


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
        mine = [f for f in _git(repo, "ls-files", "-z", env=ienv).decode("utf-8").split("\0") if f and _is_local_only(f)]
        if mine:
            raise UpdateError(f"版本紀錄裡有這台自己的檔，不上傳：{'、'.join(mine)}")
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

class _GitHubOnly(urllib.request.HTTPRedirectHandler):
    """只跟著轉到 GitHub 的 https 網址，不會被帶去沒加密或別人的網站下載程式"""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        url = urllib.parse.urlsplit(newurl)
        if url.scheme != "https" or not f".{url.hostname}".endswith((".github.com", ".githubusercontent.com")):
            raise UpdateError(f"下載被轉到別的網站，不更新：{url.scheme}://{url.hostname}")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


_opener = urllib.request.build_opener(_GitHubOnly)


def _http_get(url, limit=MAX_ZIP_BYTES):
    req = urllib.request.Request(url, headers={"User-Agent": "screenshot-toolbar-updater",
                                               "Accept": "application/vnd.github.sha"})
    with _opener.open(req, timeout=60) as r:
        data = r.read(limit + 1)
    if len(data) > limit:
        raise UpdateError("下載的檔案大得不正常，不更新")
    return data


def is_dev_copy(install_dir):
    return os.path.exists(os.path.join(install_dir, ".git"))


def local_version(install_dir):
    """這台是哪一版；剛從 GitHub 下載來裝的還沒有 版本.json，看包裡附的 發布版本.json"""
    for name in (LOCAL_VERSION_FILE, RELEASE_FILE):
        if name == RELEASE_FILE and (read_json(os.path.join(install_dir, LOCAL_VERSION_FILE)) or {}).get("更新中"):
            break  # 換到一半斷電：包裡附的版本號可能已經是新的，其他檔還是舊的，不能信（踩坑 96）
        version = (read_json(os.path.join(install_dir, name)) or {}).get("版本")
        if _is_version(version):
            return version
    return ""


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
    """有比這台新的版本就回傳；沒有、讀不到、開發這台都回傳 None。不會退回舊版，也不會再裝回剛退掉的那一版"""
    if is_dev_copy(install_dir):
        return None
    rejected = (read_json(os.path.join(install_dir, LOCAL_VERSION_FILE)) or {}).get("回復自")
    have = max(local_version(install_dir), rejected if _is_version(rejected) else "")
    rel = latest_release(fetch)
    return rel if rel and rel["版本"] > have else None


def _safe_members(zf):
    """回傳 [(去掉 GitHub 那層資料夾的相對路徑, 壓縮檔裡的項目)]。每一段都要是正常名稱：
    去掉最上層後才變成「/Users/…」的也擋得到（踩坑 86）"""
    out, tops = [], set()
    for info in zf.infolist():
        parts = info.filename.replace("\\", "/").removesuffix("/").split("/")
        if any(p != p.rstrip(" .") or not p or re.search(r'[:*?"<>|\x00-\x1f]', p) for p in parts):
            raise UpdateError(f"更新包裡有不安全的路徑：{info.filename}")
        if info.is_dir():
            continue
        tops.add(parts[0])
        rel = "/".join(parts[1:])
        if not rel or len(tops) != 1:
            raise UpdateError("更新包的資料夾結構不對")
        if _is_local_only(rel):
            raise UpdateError(f"更新包裡有這台自己的檔，不更新：{rel}")
        out.append((rel, info))
    if len(out) > MAX_FILES or sum(info.file_size for _, info in out) > MAX_UNPACKED_BYTES:
        raise UpdateError("更新包解開後大得不正常，不更新")  # zipfile 最多只會解出 file_size 這麼多，騙不過去
    return out


def prepare(release, fetch=_http_get, staging_root=None):
    """下載那一筆的 zip、檢查、解開（拿掉 GitHub 加的最上層資料夾）。回傳解好的資料夾，用完要 discard"""
    data = fetch(f"https://codeload.github.com/{REPO}/zip/{release['公開提交']}")
    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as ex:
        raise UpdateError(f"更新包壞掉（可能沒下載完）：{ex}") from ex
    with zf:
        members = dict(_safe_members(zf))
        if not all(r in members for r in REQUIRED):
            raise UpdateError("更新包裡沒有工具列主程式，不像是截圖工具")
        inside = _parse_release(zf.read(members[RELEASE_FILE])) if RELEASE_FILE in members else None
        if not inside or inside["版本"] != release["版本"]:
            raise UpdateError("更新包的版本跟清單對不上，下一輪再試")
        out = os.path.join(tempfile.mkdtemp(prefix=STAGE_PREFIX, dir=staging_root), "files")
        try:
            for rel, info in members.items():
                dst = os.path.join(out, rel)
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                with zf.open(info) as src, open(dst, "wb") as f:
                    shutil.copyfileobj(src, f)
            _write_json_atomic(_list_file(out), {rel: info.file_size for rel, info in members.items()})
        except Exception:
            discard(out)
            raise
    return out


def _list_file(staged):
    return os.path.join(os.path.dirname(staged), "清單.json")


def discard(staged):
    """丟掉 prepare 解開的暫存檔（只認得自己建的那種資料夾）"""
    stage = os.path.dirname(staged)
    if os.path.basename(stage).startswith(STAGE_PREFIX):
        shutil.rmtree(stage, ignore_errors=True)


def _staged_files(staged):
    """等工具列閒下來可能要好幾個小時，暫存檔會被系統清掉：少一個、大小不對就整包不換"""
    sizes = read_json(_list_file(staged))
    try:
        if sizes and all(os.path.getsize(os.path.join(staged, rel)) == size for rel, size in sizes.items()):
            return list(sizes)
    except OSError:
        pass
    raise UpdateError("準備好的更新檔不完整（暫存檔可能被清掉了），下一輪重新下載")


def _put(src, dst):
    """先寫在旁邊再換上去：磁碟滿、斷電時，原本的檔還是完整的"""
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    tmp = dst + ".更新中"
    try:
        shutil.copy2(src, tmp)
        os.replace(tmp, dst)
    except OSError:
        if os.path.exists(tmp):
            os.remove(tmp)
        raise


def apply_update(staged, install_dir, manifest):
    """換檔：先備份要被蓋掉的檔，出錯就整批還原。只新增、覆蓋，不刪這台的任何檔（紀錄、設定都留著）"""
    files = _staged_files(staged)
    version_file = os.path.join(install_dir, LOCAL_VERSION_FILE)
    before = read_json(version_file) or {}
    broken = False
    if before.get("更新中"):  # 上次換到一半被斷電：先退回完整的舊版，不然這次會把半新半舊的檔當成備份
        broken = not _find_backup(install_dir, before)  # 備份不見了：退不回去，但這次整包蓋過去就完整了
        if not broken:
            _put_back(install_dir, before)
        before = {k: v for k, v in before.items() if k not in ("更新中", "備份", "新增")}
        if not broken:
            _write_json_atomic(version_file, before)
    old_version = local_version(install_dir) or "未記錄"
    backup = os.path.join(install_dir, BACKUP_DIR, f"{old_version}_{datetime.now():%Y%m%d-%H%M%S}")
    added = [rel for rel in files if not os.path.exists(os.path.join(install_dir, rel))]
    plan = {"備份": backup, "新增": added}
    try:
        os.makedirs(backup, exist_ok=True)
        for rel in files:
            if rel not in added:
                _put(os.path.join(install_dir, rel), os.path.join(backup, rel))
    except OSError as ex:  # 還沒動到正式的檔：丟掉做到一半的備份就好，不用還原
        shutil.rmtree(backup, ignore_errors=True)
        raise UpdateError(f"更新前的備份做不出來，沒有換檔：{ex}") from ex
    try:
        # 動手前先記下備份在哪：換到一半斷電，也能用「回復」放回來
        _write_json_atomic(version_file, {**before, **plan, "更新中": manifest["版本"]})
        for rel in files:
            _put(os.path.join(staged, rel), os.path.join(install_dir, rel))
        _write_json_atomic(version_file, {"版本": manifest["版本"], "提交": manifest.get("提交", ""),
                                          "更新時間": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                                          **({} if broken else plan)})  # 半新半舊的備份不給「回復」用
    except OSError as ex:
        try:
            _put_back(install_dir, plan)
            _write_json_atomic(version_file, before)
        except (OSError, UpdateError) as ex2:
            raise UpdateError(f"換檔到一半失敗，而且沒有完全還原：{ex}；{ex2}。"
                              f"請執行 python 自動更新.py 回復（備份在 {backup}）") from ex
        shutil.rmtree(backup, ignore_errors=True)  # 已經全部放回去，這份跟現在一模一樣；不清的話每 30 分鐘多一份
        raise UpdateError(f"換檔到一半失敗，已還原舊版：{ex}") from ex
    return backup


def _find_backup(install_dir, info):
    """備份資料夾在哪；整個工具被搬到別的位置時，記下的路徑會失效，改在現在的 _舊版 裡找。找不到回傳 None"""
    saved = info.get("備份") or ""
    for path in (saved, os.path.join(install_dir, BACKUP_DIR, os.path.basename(saved))):
        if os.path.basename(saved) and os.path.isdir(path):
            return path
    return None


def _put_back(install_dir, info):
    """把備份放回去，更新時多出來的檔移到 _待刪（不刪檔）。放不回去的最後一起報，重跑一次也沒關係"""
    backup, failed = _find_backup(install_dir, info), []
    if not backup:
        raise UpdateError("找不到上次更新前的備份")
    for root, _, names in os.walk(backup):
        for n in names:
            src = os.path.join(root, n)
            rel = os.path.relpath(src, backup)
            try:
                _put(src, os.path.join(install_dir, rel))
            except OSError as ex:
                failed.append(f"{rel}（{ex}）")
    for rel in info.get("新增", []):
        src, trash = os.path.join(install_dir, rel), os.path.join(install_dir, "_待刪", rel)
        try:
            if os.path.exists(src):
                os.makedirs(os.path.dirname(trash), exist_ok=True)
                os.replace(src, trash)
        except OSError as ex:
            failed.append(f"{rel}（{ex}）")
    if failed:
        raise UpdateError(f"有 {len(failed)} 個檔沒放回去：{'、'.join(failed[:5])}")


def rollback(install_dir):
    """把最近一次更新前的備份放回去；回傳放回的是哪一份。退掉的那一版不會再自動裝回來"""
    info = read_json(os.path.join(install_dir, LOCAL_VERSION_FILE)) or {}
    _put_back(install_dir, info)
    backup = _find_backup(install_dir, info)
    old = os.path.basename(backup).rsplit("_", 1)[0]
    _write_json_atomic(os.path.join(install_dir, LOCAL_VERSION_FILE),
                       {"版本": "" if old == "未記錄" else old, "回復自": info.get("更新中") or info.get("版本", ""),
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
            if (setting("自動發布") or "").strip() != "是":
                print("本機設定.json 的「自動發布」不是「是」，這台不上傳")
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
