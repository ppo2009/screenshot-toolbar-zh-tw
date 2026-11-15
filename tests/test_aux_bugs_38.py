"""踩坑 38：字幕簡轉繁吃字／跨詞誤改、YouTube 網址抓錯影片"""
import importlib.util
import os
import sys

import pytest

HERE = os.path.dirname(__file__)
sys.path.insert(0, os.path.join(HERE, '..'))
sys.path.insert(0, os.path.join(HERE, '..', 'lib'))


def _load(name, file):
    spec = importlib.util.spec_from_file_location(name, os.path.join(HERE, '..', file))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


sub = _load("字幕工具_38", "字幕工具.py")
yt = _load("yt_digest_38", "yt_digest.py")


@pytest.mark.parametrize("src,want", [
    ("🎵测试结束了", "🎵測試結束了"),
    ("🎵🎵测试结束了", "🎵🎵測試結束了"),
    ("我叫𠮷田先生你好", "我叫𠮷田先生你好"),
])
def test_traditional_keeps_tail_after_emoji(src, want):
    assert sub.轉繁體(src) == want


@pytest.mark.parametrize("src,bad", [
    ("唯一只有的辦法", "一隻"), ("第一只能先這樣", "一隻"), ("統一只要一個價", "一隻"),
    ("他帶頭發起活動", "頭髮"), ("皇后面前", "後面"),
])
def test_patch_table_does_not_cross_words(src, bad):
    assert bad not in sub.轉繁體(src)


@pytest.mark.parametrize("src,want", [
    ("买了一只猫", "一隻"), ("头发很长", "頭髮"), ("在后面等", "後面"), ("然后呢", "然後"),
])
def test_patch_table_still_fixes_real_cases(src, want):
    assert want in sub.轉繁體(src)


def test_youtube_picks_real_v_param_not_rv():
    url = "https://www.youtube.com/watch?v=AAAAAAAAAAA&list=RDxx&start_radio=1&rv=BBBBBBBBBBB"
    assert yt._YT_RE.search(url).group(1) == "AAAAAAAAAAA"


@pytest.mark.parametrize("url", [
    "https://www.youtube.com/watch?v=AAAAAAAAAAA",
    "https://www.youtube.com/watch?feature=share&v=AAAAAAAAAAA",
    "https://youtu.be/AAAAAAAAAAA",
    "https://www.youtube.com/shorts/AAAAAAAAAAA",
])
def test_youtube_normal_urls(url):
    assert yt._YT_RE.search(url).group(1) == "AAAAAAAAAAA"
