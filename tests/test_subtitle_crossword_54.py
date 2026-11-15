"""踩坑 54：字幕簡轉繁的補正表單純取代，切開別的詞（電視頻道→電影片道、方面條件→方麵條件、皇后來了→皇後來了）"""
import importlib.util
import os

import pytest

HERE = os.path.dirname(__file__)
spec = importlib.util.spec_from_file_location("字幕_54", os.path.join(HERE, '..', '字幕工具.py'))
sub = importlib.util.module_from_spec(spec)
spec.loader.exec_module(sub)


@pytest.mark.parametrize("src, want", [
    ("这个电视频道每天都有新闻", "這個電視頻道每天都有新聞"),
    ("各方面条件都很好", "各方面條件都很好"),
    ("画面条件不对就重来", "畫面條件不對就重來"),
    ("皇后来了", "皇后來了"),
    ("王后来到宫殿", "王后來到宮殿"),
    ("天后面前", "天后面前"),
    ("跑了五公里面不改色", "跑了五公里面不改色"),
])
def test_no_cross_word_changes(src, want):
    assert sub.轉繁體(src) == want


@pytest.mark.parametrize("src, want", [
    ("这个视频很好看", "這個影片很好看"),
    ("我想吃面条", "我想吃麵條"),
    ("后来他走了", "後來他走了"),
    ("我们后来才知道", "我們後來才知道"),
    ("盒子里面有东西", "盒子裡面有東西"),
    ("这里面有东西", "這裡面有東西"),
    ("他在后面", "他在後面"),
])
def test_normal_words_still_fixed(src, want):
    """自我檢查：本來要補正的常見詞照樣補正"""
    assert sub.轉繁體(src) == want
