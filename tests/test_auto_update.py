"""自動上傳、自動更新（2026-12-10，董事長：先說 Google 雲端，同日改成「上傳到我的 GitHub，之後都從那邊上下傳、更新」）。
用本機的空 git 儲存庫假裝 GitHub 公開版、假 git 專案當開發這台、另一個資料夾當別台電腦；
別台下載走假的 fetch（從假公開版做出跟 GitHub 一樣的 zip）。規格第 11 節第 6 條。"""
import json
import os
import queue
import subprocess
import sys
import tkinter as tk
import zipfile
from unittest.mock import Mock

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.join(HERE, '..'), os.path.join(HERE, '..', 'lib')]
import 自動更新 as up  # noqa: E402

pytestmark = pytest.mark.integration  # 會跑 git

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


@pytest.mark.parametrize("bad", ["../外面.py", "C:/Windows/x.py", "a/../../b.py"])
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
    monkeypatch.setattr(up.urllib.request, "urlopen", lambda req, timeout: Resp())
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


def test_cli_publish_without_setting_is_quiet(monkeypatch, capsys):
    monkeypatch.setattr(up, "setting", lambda key: "")
    publish = Mock()
    monkeypatch.setattr(up, "publish", publish)
    assert up.main(["自動更新.py", "發布"]) == 0
    assert "不上傳" in capsys.readouterr().out
    publish.assert_not_called()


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
    mod.Toolbar._apply_update_when_idle(root, {"版本": "v2"}, "暫存")
    apply_.assert_called_once()
    relaunch.assert_called_once()
    root.destroy.assert_called_once_with()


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
    mod.Toolbar._apply_update_when_idle(root, {"版本": "v2"}, "暫存")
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
