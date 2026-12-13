import sys
import os

import pytest

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(HERE, "lib"))
sys.path.insert(0, HERE)


@pytest.fixture(autouse=True)
def _keep_real_logs_clean(monkeypatch, tmp_path):
    """測試不能寫進真實的紀錄檔：假資料混進去，之後查問題會被誤導（2026-11-02、11-04 都發生過）"""
    import 打字監看
    monkeypatch.setattr(打字監看, "LOG_FILE", str(tmp_path / "打字校對紀錄.txt"))
    import 工具紀錄  # 工具列.py、錄影.py 的 log() 都寫這裡（2026-11-14 拆檔第 2 批）
    monkeypatch.setattr(工具紀錄, "LOG_FILE", str(tmp_path / "重整紀錄.txt"))


@pytest.fixture(autouse=True)
def _keep_real_videos_clean(monkeypatch, tmp_path, tmp_path_factory):
    """測試錄的假影片不能進董事長真的「影片」資料夾（踩坑 60：測試替換錯對象時，假檔寫進了 C:\\Users\\ai\\Videos）"""
    import 錄影
    monkeypatch.setattr(錄影, "VIDEO_DIR", str(tmp_path / "Videos_保護"))
    # 編輯畫面另存新檔的預設資料夾也換掉，不讓測試碰到真的「圖片\截圖」（拆檔第 5 批）。
    # 工具列.py 自己那份 SAVE_DIR 是載入時抄過去的，各測試檔還是要自己替換 mod.SAVE_DIR
    import 編輯畫面
    monkeypatch.setattr(編輯畫面, "SAVE_DIR", str(tmp_path / "Pictures_保護"))
    import 螢幕視窗  # 截完會在桌面放一份：測試的假圖不能跑到真的桌面
    desktop = tmp_path_factory.mktemp("桌面")  # 不放在 tmp_path 裡：有的測試會檢查那裡是空的
    monkeypatch.setattr(螢幕視窗, "desktop_folder", lambda: str(desktop))


@pytest.fixture(autouse=True)
def _no_real_word_list(monkeypatch, tmp_path):
    """測試不讀電腦上的新酷音詞表：結果要跟電腦裝了什麼無關。要測詞表的測試自己把詞表傳進去。
    詞表 2026-11-15 起由使用的人保管（打字校對.WordList），預設路徑換成不存在的檔＝空詞表"""
    import 打字校對
    monkeypatch.setattr(打字校對, "WORD_LIST", str(tmp_path / "沒有詞表.txt"))
