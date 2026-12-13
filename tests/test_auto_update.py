"""自動上傳、自動更新（2026-12-10，董事長：先說 Google 雲端，同日改成「上傳到我的 GitHub，之後都從那邊上下傳、更新」）。
用本機的空 git 儲存庫假裝 GitHub 公開版、假 git 專案當開發這台、另一個資料夾當別台電腦；
別台下載走假的 fetch（從假公開版做出跟 GitHub 一樣的 zip）。規格第 11 節第 6 條。"""
import json
import os
import queue
import subprocess
import sys
import threading
import tkinter as tk
import urllib.parse
import zipfile
from unittest.mock import Mock

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.join(HERE, '..'), os.path.join(HERE, '..', 'lib')]
import 自動更新 as up  # noqa: E402

pytestmark = pytest.mark.integration  # 會跑 git


@pytest.fixture(autouse=True)
def _own_temp(monkeypatch, tmp_path):
    """暫存檔放測試自己的資料夾：以前每跑一次就在真的 %TEMP% 留下十幾份（踩坑 85）"""
    monkeypatch.setattr(up.tempfile, "tempdir", str(tmp_path))


ID = ["-c", "user.name=測試", "-c", "user.email=t@example.invalid"]
# 在 pre-commit 裡跑時，git 會把作者、索引檔等環境變數傳下來，蓋過測試自己設的；先拿掉
CLEAN_ENV = {k: v for k, v in os.environ.items() if not k.startswith(("GIT_AUTHOR_", "GIT_COMMITTER_"))
             and k not in ("GIT_INDEX_FILE", "GIT_DIR", "GIT_WORK_TREE")}


def git(repo, *args, env=None):
    return subprocess.run(["git", *ID, *args], cwd=repo, check=True, capture_output=True,
                          env={**CLEAN_ENV, **(env or {})}).stdout.decode().strip()


@pytest.fixture
def public(tmp_path):
    """假的 GitHub 公開版：已經有第一版（README、LICENSE、清過的舊程式）"""
    seed = tmp_path / "公開版種子"
    seed.mkdir()
    git(seed, "init", "-q", "-b", "main")
    (seed / "README.md").write_text("小小工具", encoding="utf-8")
    (seed / "LICENSE").write_text("MIT", encoding="utf-8")
    (seed / "工具列.py").write_text("VERSION = 0\n", encoding="utf-8")
    git(seed, "add", "-A")
    subprocess.run(["git", "-c", "user.name=ppo2009", "-c", "user.email=ppo2009@users.noreply.github.com", "commit",
                    "-q", "-m", "第一版"], cwd=seed, check=True, capture_output=True, env=CLEAN_ENV)
    bare = tmp_path / "公開版.git"
    subprocess.run(["git", "clone", "-q", "--bare", str(seed), str(bare)], check=True, capture_output=True,
                   env=CLEAN_ENV)
    return bare


@pytest.fixture
def dev(tmp_path):
    repo = tmp_path / "開發"
    repo.mkdir()
    git(repo, "init", "-q", "-b", "main")
    (repo / "截圖.pyw").write_text("import 工具列\n", encoding="utf-8")
    (repo / "工具列.py").write_text("VERSION = 1\n", encoding="utf-8")
    (repo / "子資料夾").mkdir()
    (repo / "子資料夾" / "a.txt").write_text("一", encoding="utf-8")
    (repo / ".env").write_text("SECRET=不能傳出去", encoding="utf-8")
    (repo / ".gitignore").write_text(".env\n", encoding="utf-8")
    (repo / "obs設定.json").write_text('{"password": "真的密碼"}', encoding="utf-8")
    (repo / "CLAUDE.md").write_text("內部規則", encoding="utf-8")
    (repo / ".claude").mkdir()
    (repo / ".claude" / "settings.json").write_text("{}", encoding="utf-8")
    (repo / "平板打字工具.pyw").write_text("", encoding="utf-8")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "第一版")
    return repo


@pytest.fixture
def other(tmp_path):
    d = tmp_path / "別台"
    d.mkdir()
    (d / "工具列.py").write_text("VERSION = 0\n", encoding="utf-8")
    (d / "本機設定.json").write_text('{"ffmpeg": "x"}', encoding="utf-8")
    (d / "重整紀錄.txt").write_text("這台自己的紀錄", encoding="utf-8")
    return d


def fake_github(bare):
    """照 GitHub 的三個網址回應：最新一筆的 sha、某一筆的檔案、某一筆的 zip（最上層多一層資料夾）"""
    calls = []

    def fetch(url):
        assert url.isascii(), url  # 真的 urllib 送不出含中文的網址
        url = urllib.parse.unquote(url)
        calls.append(url)
        if url.endswith("/commits/main"):
            return git(bare, "rev-parse", "main").encode()
        if url.startswith("https://raw.githubusercontent.com/"):
            sha, name = url.split("/")[-2:]
            return subprocess.run(["git", "show", f"{sha}:{up.RELEASE_FILE}"], cwd=bare, capture_output=True,
                                  check=True, env=CLEAN_ENV).stdout
        if url.startswith("https://codeload.github.com/"):
            sha = url.rsplit("/", 1)[1]
            return subprocess.run(["git", "archive", "--format=zip", f"--prefix=screenshot-toolbar-zh-tw-{sha}/",
                                   sha], cwd=bare, capture_output=True, check=True, env=CLEAN_ENV).stdout
        raise AssertionError(url)
    fetch.calls = calls
    return fetch


def commit_change(repo, text, msg):
    (repo / "工具列.py").write_text(text, encoding="utf-8")
    git(repo, "commit", "-q", "-am", msg,
        env={"GIT_COMMITTER_DATE": "2099-01-01T00:00:00"})  # 版本名看的是提交時間，往後推


def public_files(bare):
    return set(git(bare, "-c", "core.quotepath=off", "ls-tree", "-r", "--name-only", "main").splitlines())


def test_publish_pushes_clean_snapshot(dev, public):
    v = up.publish(str(dev), str(public))
    files = public_files(public)
    assert {"工具列.py", "截圖.pyw", "子資料夾/a.txt", up.RELEASE_FILE} <= files
    assert {"README.md", "LICENSE"} <= files  # 公開版自己的說明、授權留著
    for secret in (".env", "obs設定.json", "CLAUDE.md", ".claude/settings.json", "平板打字工具.pyw"):
        assert secret not in files  # 金鑰、OBS 密碼、內部文件、平板相關不上傳
    info = json.loads(git(public, "show", f"main:{up.RELEASE_FILE}"))
    assert info["版本"] == v and info["提交"] == git(dev, "rev-parse", "HEAD")
    # 內部版的提交（裡面有 OBS 密碼）不能跟著推上去：公開版只多一筆，而且是接在公開版第一版後面
    assert git(public, "rev-list", "--count", "main") == "2"
    r = subprocess.run(["git", "cat-file", "-e", git(dev, "rev-parse", "HEAD")], cwd=public, capture_output=True,
                       env=CLEAN_ENV)
    assert r.returncode != 0
    assert git(public, "log", "-1", "--format=%ae", "main") == "ppo2009@users.noreply.github.com"


def test_publish_same_commit_twice_is_skipped(dev, public):
    assert up.publish(str(dev), str(public))
    assert up.publish(str(dev), str(public)) is None
    assert git(public, "rev-list", "--count", "main") == "2"


def test_publish_unreachable_remote_raises(dev, tmp_path):
    with pytest.raises(up.UpdateError, match="fetch"):
        up.publish(str(dev), str(tmp_path / "不存在.git"))


def test_full_cycle_other_pc_updates_and_keeps_local_files(dev, public, other):
    fetch = fake_github(public)
    up.publish(str(dev), str(public))
    m = up.newer_release(str(other), fetch)
    assert m
    staged = up.prepare(m, fetch)
    backup = up.apply_update(staged, str(other), m)
    assert (other / "工具列.py").read_text(encoding="utf-8") == "VERSION = 1\n"
    assert (other / "子資料夾" / "a.txt").exists()
    assert not (other / "obs設定.json").exists()
    assert (other / "重整紀錄.txt").read_text(encoding="utf-8") == "這台自己的紀錄"  # 這台自己的檔不動
    assert (other / "本機設定.json").read_text(encoding="utf-8") == '{"ffmpeg": "x"}'
    assert open(os.path.join(backup, "工具列.py"), encoding="utf-8").read() == "VERSION = 0\n"  # 舊檔有備份
    assert up.local_version(str(other)) == m["版本"]
    assert up.newer_release(str(other), fetch) is None  # 更新完就不再更新同一版

    commit_change(dev, "VERSION = 2\n", "第二版")
    up.publish(str(dev), str(public))
    m2 = up.newer_release(str(other), fetch)
    assert m2 and m2["版本"] > m["版本"]
    up.apply_update(up.prepare(m2, fetch), str(other), m2)
    assert (other / "工具列.py").read_text(encoding="utf-8") == "VERSION = 2\n"


def test_never_downgrades(dev, public, other):
    up.publish(str(dev), str(public))
    (other / up.LOCAL_VERSION_FILE).write_text(json.dumps({"版本": "99991231-000000-fffffff"}), encoding="utf-8")
    assert up.newer_release(str(other), fake_github(public)) is None


def test_dev_copy_never_auto_updates(dev, public):
    up.publish(str(dev), str(public))
    fetch = fake_github(public)
    assert up.newer_release(str(dev), fetch) is None  # 有 .git 的開發這台不能被蓋掉
    assert fetch.calls == []  # 連問都不問


def test_bad_answers_from_github_mean_no_update(other):
    assert up.newer_release(str(other), lambda url: b"<html>rate limit</html>") is None
    sha = "a" * 40
    assert up.newer_release(str(other), lambda url: sha.encode() if "commits" in url else b"not json") is None


def _release_zip(files, prefix="screenshot-toolbar-zh-tw-abc/"):
    import io
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, text in files.items():
            zf.writestr(prefix + name if prefix is not None else name, text)
    return buf.getvalue()


REL = {"版本": "20990101-000000-bad0000", "公開提交": "a" * 40}
GOOD = {"截圖.pyw": "", "工具列.py": "", up.RELEASE_FILE: json.dumps({"版本": REL["版本"]})}


def test_good_zip_is_unpacked_without_github_folder():
    out = up.prepare(REL, lambda url: _release_zip(GOOD))
    assert sorted(os.listdir(out)) == sorted(GOOD)


def test_half_downloaded_zip_is_rejected():
    data = _release_zip(GOOD)
    with pytest.raises(up.UpdateError, match="壞掉"):
        up.prepare(REL, lambda url: data[:len(data) // 2])


def test_zip_version_must_match_release():
    files = {**GOOD, up.RELEASE_FILE: json.dumps({"版本": "20000101-000000-old0000"})}
    with pytest.raises(up.UpdateError, match="對不上"):
        up.prepare(REL, lambda url: _release_zip(files))


@pytest.mark.parametrize("bad", ["../外面.py", "C:/Windows/x.py", "a/../../b.py", "/Users/x.bat", "//host/share/x.py", "\\Users\\x.bat",
                                 "a//b.py", "./x.py", "x.py:流", "x.py "])
def test_unsafe_zip_paths_rejected(bad):
    data = _release_zip({**GOOD, bad: "惡意"})
    with pytest.raises(up.UpdateError, match="不安全"):
        up.prepare(REL, lambda url: data)


def test_zip_without_single_top_folder_rejected():
    with pytest.raises(up.UpdateError, match="結構"):
        up.prepare(REL, lambda url: _release_zip(GOOD, prefix=None))


def test_zip_without_toolbar_rejected():
    files = {"別的程式.py": "", up.RELEASE_FILE: json.dumps({"版本": REL["版本"]})}
    with pytest.raises(up.UpdateError, match="不像是截圖工具"):
        up.prepare(REL, lambda url: _release_zip(files))


def test_oversized_download_rejected(monkeypatch):
    class Resp:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self, n):
            return b"x" * n
    monkeypatch.setattr(up._opener, "open", lambda req, timeout: Resp())
    with pytest.raises(up.UpdateError, match="大得不正常"):
        up._http_get("https://example.invalid/x", limit=10)


def test_failure_mid_apply_restores_old_files(dev, public, other, monkeypatch):
    fetch = fake_github(public)
    up.publish(str(dev), str(public))
    m = up.newer_release(str(other), fetch)
    staged = up.prepare(m, fetch)
    real = up.shutil.copy2
    calls = {"n": 0}

    def flaky(src, dst, *a, **k):
        if os.path.abspath(dst).startswith(str(other)) and up.BACKUP_DIR not in dst:
            calls["n"] += 1
            if calls["n"] == 3:  # 換到第三個檔時磁碟出錯
                raise OSError("磁碟出錯")
        return real(src, dst, *a, **k)
    monkeypatch.setattr(up.shutil, "copy2", flaky)
    with pytest.raises(up.UpdateError, match="已還原"):
        up.apply_update(staged, str(other), m)
    monkeypatch.setattr(up.shutil, "copy2", real)
    assert (other / "工具列.py").read_text(encoding="utf-8") == "VERSION = 0\n"
    assert not (other / "截圖.pyw").exists()  # 新增的檔移到 _待刪，不留半套
    assert up.local_version(str(other)) == ""


def test_rollback_puts_old_version_back(dev, public, other):
    fetch = fake_github(public)
    up.publish(str(dev), str(public))
    m = up.newer_release(str(other), fetch)
    up.apply_update(up.prepare(m, fetch), str(other), m)
    up.rollback(str(other))
    assert (other / "工具列.py").read_text(encoding="utf-8") == "VERSION = 0\n"
    with pytest.raises(up.UpdateError):
        up.rollback(str(other))  # 回復後沒有再上一份備份


@pytest.mark.parametrize("value", ["", None, "否", "false", "0"])
def test_cli_publish_only_when_set_to_yes(monkeypatch, capsys, value):
    monkeypatch.setattr(up, "setting", lambda key: value)
    publish = Mock()
    monkeypatch.setattr(up, "publish", publish)
    assert up.main(["自動更新.py", "發布"]) == 0
    assert "不上傳" in capsys.readouterr().out
    publish.assert_not_called()


# --- 2026-12-13 整套審查第二批（踩坑 85、86） ---

def installed(dev, public, other):
    """發布一版並裝到別台，回傳 (版本資料, fetch)"""
    fetch = fake_github(public)
    up.publish(str(dev), str(public))
    m = up.newer_release(str(other), fetch)
    up.apply_update(up.prepare(m, fetch), str(other), m)
    return m, fetch


def test_rolled_back_version_is_not_installed_again(dev, public, other):
    m, fetch = installed(dev, public, other)
    up.rollback(str(other))
    assert up.newer_release(str(other), fetch) is None
    commit_change(dev, "VERSION = 2\n", "修好的版本")
    up.publish(str(dev), str(public))
    assert up.newer_release(str(other), fetch)["版本"] > m["版本"]  # 修好的新版照樣裝


def test_rollback_moves_added_files_away(dev, public, other):
    installed(dev, public, other)
    assert (other / "截圖.pyw").exists()
    up.rollback(str(other))
    assert not (other / "截圖.pyw").exists() and (other / "_待刪" / "截圖.pyw").exists()
    assert (other / "重整紀錄.txt").exists()


def test_rollback_failure_says_so_and_can_be_retried(dev, public, other, monkeypatch):
    installed(dev, public, other)
    real = up.os.replace
    monkeypatch.setattr(up.os, "replace", lambda a, b: (_ for _ in ()).throw(PermissionError("鎖住")))
    with pytest.raises(up.UpdateError, match="沒放回去"):
        up.rollback(str(other))
    monkeypatch.setattr(up.os, "replace", real)
    up.rollback(str(other))
    assert (other / "工具列.py").read_text(encoding="utf-8") == "VERSION = 0\n"


@pytest.mark.parametrize("gone", ["全部", "一個檔", "變小"])
def test_staged_files_cleaned_while_waiting(dev, public, other, gone):
    """等閒置時暫存檔被系統清掉：不能一個檔都沒換卻記成新版"""
    fetch = fake_github(public)
    up.publish(str(dev), str(public))
    m = up.newer_release(str(other), fetch)
    staged = up.prepare(m, fetch)
    if gone == "全部":
        up.discard(staged)
    elif gone == "一個檔":
        os.remove(os.path.join(staged, "工具列.py"))
    else:
        open(os.path.join(staged, "工具列.py"), "w").close()
    with pytest.raises(up.UpdateError, match="不完整"):
        up.apply_update(staged, str(other), m)
    assert up.local_version(str(other)) == ""
    assert (other / "工具列.py").read_text(encoding="utf-8") == "VERSION = 0\n"


def test_version_file_write_failure_restores(dev, public, other, monkeypatch):
    fetch = fake_github(public)
    up.publish(str(dev), str(public))
    m = up.newer_release(str(other), fetch)
    staged = up.prepare(m, fetch)
    real = up._write_json_atomic

    def fail_final(path, data):
        if data.get("版本") == m["版本"]:
            raise OSError("磁碟滿")
        real(path, data)
    monkeypatch.setattr(up, "_write_json_atomic", fail_final)
    with pytest.raises(up.UpdateError, match="已還原"):
        up.apply_update(staged, str(other), m)
    assert (other / "工具列.py").read_text(encoding="utf-8") == "VERSION = 0\n"
    assert not (other / "截圖.pyw").exists()
    assert os.listdir(other / up.BACKUP_DIR) == []  # 還原完的備份不留，不會每 30 分鐘多一份


def test_power_cut_mid_update_can_be_rolled_back(dev, public, other, monkeypatch):
    """換到一半斷電：回復放得回來；工具列還開得起來的話，下一輪也會先退回完整舊版再換"""
    fetch = fake_github(public)
    up.publish(str(dev), str(public))
    m = up.newer_release(str(other), fetch)
    staged = up.prepare(m, fetch)
    real, n = up._put, []

    class PowerCut(BaseException):
        pass

    def cut(src, dst):
        if dst.startswith(str(other)) and up.BACKUP_DIR not in dst:
            n.append(dst)
            if len(n) == 4:
                raise PowerCut
        real(src, dst)
    for recover in ("回復", "下一輪"):
        n.clear()
        monkeypatch.setattr(up, "_put", cut)
        with pytest.raises(PowerCut):
            up.apply_update(staged, str(other), m)
        monkeypatch.setattr(up, "_put", real)
        if recover == "回復":
            up.rollback(str(other))
            assert (other / "工具列.py").read_text(encoding="utf-8") == "VERSION = 0\n"
            assert not (other / "截圖.pyw").exists()
        else:
            backup = up.apply_update(staged, str(other), m)
            assert open(os.path.join(backup, "工具列.py"), encoding="utf-8").read() == "VERSION = 0\n"
            assert not os.path.exists(os.path.join(backup, "截圖.pyw"))
            assert up.local_version(str(other)) == m["版本"]


class PowerCut(BaseException):
    pass


def _cut_after_version_file(other, staged, m, monkeypatch):
    """換檔換到 發布版本.json 已經是新的、其他檔還沒換完時斷電"""
    real = up._put

    def cut(src, dst):
        if dst == str(other / "工具列.py"):
            real(os.path.join(staged, up.RELEASE_FILE), str(other / up.RELEASE_FILE))
            raise PowerCut
        real(src, dst)
    with monkeypatch.context() as patch:
        patch.setattr(up, "_put", cut)
        with pytest.raises(PowerCut):
            up.apply_update(staged, str(other), m)


def test_power_cut_on_the_very_first_update_is_noticed(dev, public, other, monkeypatch):
    """剛下載來裝的電腦只有包裡附的版本號，換到一半它已經是新的：不能因此以為換好了（踩坑 96）"""
    fetch = fake_github(public)
    up.publish(str(dev), str(public))
    (other / up.RELEASE_FILE).write_text(json.dumps({"版本": "20200101-000000-aaaaaaa"}), encoding="utf-8")
    m = up.newer_release(str(other), fetch)
    staged = up.prepare(m, fetch)
    _cut_after_version_file(other, staged, m, monkeypatch)
    assert up.newer_release(str(other), fetch)["版本"] == m["版本"]
    backup = up.apply_update(staged, str(other), m)
    assert os.path.basename(backup).startswith("20200101-000000-aaaaaaa")  # 先退回完整的舊版才備份
    assert up.newer_release(str(other), fetch) is None


@pytest.mark.parametrize("what", ["搬家", "不見"])
def test_power_cut_then_backup_moved_or_gone(dev, public, other, monkeypatch, what):
    fetch = fake_github(public)
    up.publish(str(dev), str(public))
    m = up.newer_release(str(other), fetch)
    staged = up.prepare(m, fetch)
    _cut_after_version_file(other, staged, m, monkeypatch)
    if what == "搬家":  # 整個工具資料夾換了位置，記下的路徑失效
        info = json.loads((other / up.LOCAL_VERSION_FILE).read_text(encoding="utf-8"))
        info["備份"] = os.path.join("Z:\\以前的位置", up.BACKUP_DIR, os.path.basename(info["備份"]))
        (other / up.LOCAL_VERSION_FILE).write_text(json.dumps(info), encoding="utf-8")
        up.rollback(str(other))
        assert (other / "工具列.py").read_text(encoding="utf-8") == "VERSION = 0\n"
        return
    os.rename(other / up.BACKUP_DIR, other / "別的名字")
    with pytest.raises(up.UpdateError, match="找不到"):
        up.rollback(str(other))
    up.apply_update(staged, str(other), m)  # 退不回去，但整包蓋過去就完整了
    assert up.local_version(str(other)) == m["版本"] and up.newer_release(str(other), fetch) is None
    with pytest.raises(up.UpdateError, match="找不到"):
        up.rollback(str(other))  # 那份備份半新半舊，不能拿來回復


def test_backup_failure_touches_nothing(dev, public, other, monkeypatch):
    fetch = fake_github(public)
    up.publish(str(dev), str(public))
    m = up.newer_release(str(other), fetch)
    staged = up.prepare(m, fetch)

    def full(src, dst):
        assert up.BACKUP_DIR in dst, "備份還沒做好就動到正式的檔"
        raise OSError("磁碟滿")
    monkeypatch.setattr(up, "_put", full)
    with pytest.raises(up.UpdateError, match="沒有換檔"):
        up.apply_update(staged, str(other), m)
    assert os.listdir(other / up.BACKUP_DIR) == [] and not (other / up.LOCAL_VERSION_FILE).exists()


def test_toolbar_looks_twice_before_updating(monkeypatch):
    """背景工作剛做完、結果視窗還沒開的瞬間也像閒著：隔一秒再看一次才換"""
    mod = toolbar_mod()
    root = fake_toolbar(Mock())
    root._update_idle = lambda: True
    apply_ = Mock()
    monkeypatch.setattr(mod.自動更新, "apply_update", apply_)
    mod.Toolbar._apply_update_when_idle(root, {"版本": "v2"}, "暫存")
    apply_.assert_not_called()
    assert root.after.call_args.args[0] == 1000 and root.after.call_args.args[-1] is True


def test_unrestorable_failure_is_not_called_restored(dev, public, other, monkeypatch):
    fetch = fake_github(public)
    up.publish(str(dev), str(public))
    m = up.newer_release(str(other), fetch)
    staged = up.prepare(m, fetch)
    real = up._put

    def broken(src, dst):
        if dst.endswith("工具列.py") and up.BACKUP_DIR not in dst:
            raise OSError("鎖住")
        real(src, dst)
    monkeypatch.setattr(up, "_put", broken)
    with pytest.raises(up.UpdateError, match="沒有完全還原.*回復"):
        up.apply_update(staged, str(other), m)


@pytest.mark.parametrize("mine", [".env", "本機設定.json", "修正詞庫.json", "_舊版/x.py", "版本.json", "LIB/PIL/x.py",
                                  "工具列心跳_截圖.json", ".git/config"])
def test_package_cannot_overwrite_this_pcs_files(mine):
    with pytest.raises(up.UpdateError, match="自己的檔"):
        up.prepare(REL, lambda url: _release_zip({**GOOD, mine: "x"}))


def test_publish_refuses_this_pcs_files(dev, public):
    (dev / "修正詞庫.json").write_text("{}", encoding="utf-8")
    git(dev, "add", "-f", "修正詞庫.json")
    git(dev, "commit", "-q", "-m", "不小心加進來")
    with pytest.raises(up.UpdateError, match="修正詞庫"):
        up.publish(str(dev), str(public))
    assert git(public, "rev-list", "--count", "main") == "1"


def test_zip_bomb_is_rejected(monkeypatch, tmp_path):
    monkeypatch.setattr(up, "MAX_UNPACKED_BYTES", 1000)
    with pytest.raises(up.UpdateError, match="大得不正常"):
        up.prepare(REL, lambda url: _release_zip({**GOOD, "大.txt": "0" * 5000}))
    assert not [n for n in os.listdir(tmp_path) if n.startswith(up.STAGE_PREFIX)]


def test_discard_only_touches_its_own_folder(tmp_path):
    keep = tmp_path / "重要" / "files"
    keep.mkdir(parents=True)
    up.discard(str(keep))
    assert keep.exists()
    staged = up.prepare(REL, lambda url: _release_zip(GOOD))
    up.discard(staged)
    assert not os.path.exists(os.path.dirname(staged))


@pytest.mark.parametrize("url,ok", [("https://codeload.github.com/x", True), ("https://objects.githubusercontent.com/x", True),
                                    ("http://github.com/x", False), ("https://evilgithub.com/x", False)])
def test_redirect_only_to_github_https(url, ok):
    req = up.urllib.request.Request("https://github.com/a")
    if ok:
        assert up._GitHubOnly().redirect_request(req, None, 302, "", {}, url).full_url == url
    else:
        with pytest.raises(up.UpdateError, match="別的網站"):
            up._GitHubOnly().redirect_request(req, None, 302, "", {}, url)


@pytest.mark.parametrize("bad", [None, 5, "../../x", "99999999"])
def test_broken_version_value_does_not_block_updates(dev, public, other, bad):
    up.publish(str(dev), str(public))
    (other / up.LOCAL_VERSION_FILE).write_text(json.dumps({"版本": bad}), encoding="utf-8")
    assert up.newer_release(str(other), fake_github(public))
    assert up._parse_release(json.dumps({"版本": bad})) is None


def test_fresh_download_is_not_updated_again(dev, public, other):
    v = up.publish(str(dev), str(public))
    (other / up.RELEASE_FILE).write_text(json.dumps({"版本": v}), encoding="utf-8")
    assert up.newer_release(str(other), fake_github(public)) is None


def test_stuck_git_does_not_hang_commit(monkeypatch):
    def run(cmd, timeout=None, **kw):
        raise subprocess.TimeoutExpired(cmd, timeout)
    monkeypatch.setattr(up.subprocess, "run", run)
    with pytest.raises(up.UpdateError, match="fetch 超過"):
        up._git(".", "fetch", "-q")


def test_excluded_files_really_exist_in_this_repo():
    """EXCLUDE 的名字寫錯就等於沒排除：每一項都要對得到這個專案裡真的檔"""
    root = os.path.join(HERE, "..")
    for name in up.EXCLUDE:
        assert os.path.exists(os.path.join(root, name)), name


# --- 工具列這一端 ----------------------------------------------------------------------------

spec_mod = None


def toolbar_mod():
    global spec_mod
    if spec_mod is None:
        import importlib.util
        spec = importlib.util.spec_from_file_location("截圖_update", os.path.join(HERE, '..', '工具列.py'))
        spec_mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(spec_mod)
    return spec_mod


def fake_toolbar(root, **state):
    root.busy, root.rec_busy, root.rec_since, root.reload_busy = False, False, None, False
    for k, v in state.items():
        setattr(root, k, v)
    return root


def test_toolbar_waits_until_idle(monkeypatch):
    mod = toolbar_mod()
    root = tk.Tk()
    root.withdraw()
    try:
        fake_toolbar(root, busy=True)
        assert not mod.Toolbar._update_idle(root)
        fake_toolbar(root, rec_since=123.0)
        assert not mod.Toolbar._update_idle(root)
        fake_toolbar(root)
        assert mod.Toolbar._update_idle(root)
        win = tk.Toplevel(root)
        win.geometry("10x10+-6000+-6000")
        win.update()
        assert not mod.Toolbar._update_idle(root)  # 開著對話、釘圖等視窗：重開會把它關掉，先不換
        win.withdraw()
        win.update()
        assert mod.Toolbar._update_idle(root)  # 藏起來的不算
        win.iconify()
        win.update()
        assert not mod.Toolbar._update_idle(root)  # 縮到工作列的對話還開著
        win.destroy()
        panel = tk.Frame(root)
        dict_win = tk.Toplevel(panel)  # 詞庫管理掛在文字修正底下，不是工具列的第一層
        dict_win.geometry("10x10+-6000+-6000")
        dict_win.update()
        assert not mod.Toolbar._update_idle(root)
        dict_win.destroy()
        stop = threading.Event()
        job = threading.Thread(target=stop.wait, name="工作中：字幕")
        job.start()
        assert not mod.Toolbar._update_idle(root)  # 背景在做字幕、讀網頁
        stop.set()
        job.join()
        assert mod.Toolbar._update_idle(root)
    finally:
        root.destroy()


def test_toolbar_applies_and_relaunches_when_idle(monkeypatch):
    mod = toolbar_mod()
    root = fake_toolbar(Mock())
    root._update_idle = lambda: True
    apply_, relaunch = Mock(return_value="備份"), Mock()
    monkeypatch.setattr(mod.自動更新, "apply_update", apply_)
    monkeypatch.setattr(mod.自動更新, "relaunch_toolbar", relaunch)
    monkeypatch.setattr(mod, "log", lambda *a: None)
    mod.Toolbar._apply_update_when_idle(root, {"版本": "v2"}, "暫存", sure=True)
    apply_.assert_called_once()
    relaunch.assert_called_once()
    root.destroy.assert_called_once_with()


def test_old_window_is_hidden_before_new_one_starts(monkeypatch):
    """新的工具列看到舊視窗還在就會自己退出，所以要先藏起來；開不成要再顯示（踩坑 85）"""
    mod = toolbar_mod()
    monkeypatch.setattr(mod.自動更新, "apply_update", lambda *a: "備份")
    monkeypatch.setattr(mod, "log", lambda *a: None)
    root = tk.Tk()
    try:
        root.overrideredirect(True)
        root.geometry("10x10+-6000+-6000")
        root.update()
        fake_toolbar(root)
        seen = []

        def relaunch(folder):
            seen.append(mod.toolbar_window_alive(find=lambda: root.winfo_id()))
            raise OSError("開不起來")
        monkeypatch.setattr(mod.自動更新, "relaunch_toolbar", relaunch)
        assert mod.toolbar_window_alive(find=lambda: root.winfo_id())
        root._update_idle = lambda: True
        mod.Toolbar._apply_update_when_idle(root, {"版本": "v2"}, "暫存", sure=True)
        root.update()
        assert seen == [False]
        assert mod.toolbar_window_alive(find=lambda: root.winfo_id())
    finally:
        root.destroy()


def test_long_jobs_are_named_so_update_waits():
    """不能中斷的背景工作，執行緒名稱要用「工作中：」開頭，更新才知道要等"""
    src = open(os.path.join(HERE, "..", "工具列.py"), encoding="utf-8").read()
    src += open(os.path.join(HERE, "..", "文字修正.pyw"), encoding="utf-8").read()
    for job in ("字幕", "救回錄影", "讀網頁", "看影片", "潤稿"):
        assert f'name="工作中：{job}"' in src, job


def test_toolbar_busy_postpones_and_failure_keeps_running(monkeypatch):
    mod = toolbar_mod()
    root = fake_toolbar(Mock())
    root._update_idle = lambda: False
    apply_ = Mock()
    monkeypatch.setattr(mod.自動更新, "apply_update", apply_)
    mod.Toolbar._apply_update_when_idle(root, {"版本": "v2"}, "暫存")
    apply_.assert_not_called()
    assert root.after.call_args.args[0] == 60 * 1000  # 一分鐘後再看

    root = fake_toolbar(Mock())
    root._update_idle = lambda: True
    monkeypatch.setattr(mod.自動更新, "apply_update", Mock(side_effect=up.UpdateError("壞了")))
    monkeypatch.setattr(mod, "log", lambda *a: None)
    mod.Toolbar._apply_update_when_idle(root, {"版本": "v2"}, "暫存", sure=True)
    root.destroy.assert_not_called()  # 換不成就維持原版本繼續跑
    assert root._update_running is False


def test_toolbar_skips_dev_copy(monkeypatch):
    mod = toolbar_mod()
    root = Mock()
    root.__dict__["_update_running"] = False
    newer = Mock()
    monkeypatch.setattr(mod.自動更新, "newer_release", newer)
    monkeypatch.setattr(mod.自動更新, "is_dev_copy", lambda d: True)
    mod.Toolbar._update_tick(root)
    assert root._update_running is False  # 開發這台不開背景工作
    newer.assert_not_called()


def test_toolbar_checks_github_in_background(monkeypatch):
    mod = toolbar_mod()
    root = Mock()
    root.__dict__["_update_running"] = False
    monkeypatch.setattr(mod.自動更新, "is_dev_copy", lambda d: False)
    monkeypatch.setattr(mod.自動更新, "newer_release", lambda d: None)
    mod.Toolbar._update_tick(root)
    assert root._update_running is True
    q = root._update_poll.call_args.args[0]
    assert q.get(timeout=5) == (None, None, None)  # 沒有新版：背景回報「沒事」


def test_toolbar_poll_handles_error_and_nothing_new(monkeypatch):
    mod = toolbar_mod()
    root = Mock()
    monkeypatch.setattr(mod, "log_once", Mock())
    q = queue.Queue()
    q.put((None, None, OSError("沒網路")))
    mod.Toolbar._update_poll(root, q)
    assert root._update_running is False
    mod.log_once.assert_called_once()
    root = Mock()
    q.put((None, None, None))
    mod.Toolbar._update_poll(root, q)
    assert root._update_running is False
    root._apply_update_when_idle.assert_not_called()
