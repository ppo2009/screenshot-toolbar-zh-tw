"""
YouTube 影片重點測試（yt_digest.py）：用假的 Google 回應，不連網路、不花額度。
"""
import io
import json
import os
import sys
import urllib.error

import pytest

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
import yt_digest  # noqa: E402

FAKE_KEY = "AIzaFAKEFAKEFAKEFAKEFAKE1234"
MODELS = {"models": [
    {"name": "models/gemini-9.0-flash-lite", "supportedGenerationMethods": ["generateContent"]},
    {"name": "models/gemini-8.5-flash", "supportedGenerationMethods": ["generateContent"]},
    {"name": "models/gemini-9.0-flash", "supportedGenerationMethods": ["generateContent"]},
    {"name": "models/gemini-9.0-pro", "supportedGenerationMethods": ["generateContent"]},
    {"name": "models/embedding-001", "supportedGenerationMethods": ["embedContent"]},
]}


@pytest.mark.parametrize("text,vid", [
    ("https://www.youtube.com/watch?v=dQw4w9WgXcQ", "dQw4w9WgXcQ"),
    ("看這個 https://youtu.be/dQw4w9WgXcQ?t=30 很讚", "dQw4w9WgXcQ"),
    ("https://www.youtube.com/watch?list=PL1&v=abcdefghijk&t=5", "abcdefghijk"),
    ("https://www.youtube.com/shorts/abcdefghijk", "abcdefghijk"),
    ("https://m.youtube.com/watch?v=abcdefghijk", "abcdefghijk"),
])
def test_find_youtube_url(text, vid):
    url, got = yt_digest.find_youtube_url(text)
    assert got == vid and url == f"https://www.youtube.com/watch?v={vid}"


def test_not_youtube():
    assert yt_digest.find_youtube_url("https://example.com/watch?v=abcdefghijk") is None
    assert yt_digest.find_youtube_url("") is None


def test_pick_newest_flash_not_lite():
    assert yt_digest.pick_model(FAKE_KEY, lambda m, u, k, b=None: MODELS) == "models/gemini-9.0-flash"


def test_load_gemini_key(tmp_path):
    env = tmp_path / ".env"
    env.write_text("ANTHROPIC_API_KEY=x\nGEMINI_API_KEY=" + FAKE_KEY + "\n", encoding="utf-8")
    assert yt_digest.load_gemini_key(str(env)) == FAKE_KEY
    env.write_text("ANTHROPIC_API_KEY=x\n", encoding="utf-8")
    assert yt_digest.load_gemini_key(str(env)) is None


def test_digest_sends_youtube_url_and_prompt():
    seen = {}

    def http(method, url, key, body=None):
        if method == "GET":
            return MODELS
        seen.update(url=url, key=key, body=body)
        return {"candidates": [{"content": {"parts": [{"text": "## 一句話：教你用 AI 寫程式"}]}}]}

    text, model = yt_digest.digest("https://www.youtube.com/watch?v=abcdefghijk", FAKE_KEY, http)
    assert text.startswith("## 一句話") and model == "gemini-9.0-flash"
    parts = seen["body"]["contents"][0]["parts"]
    assert parts[0]["file_data"]["file_uri"] == "https://www.youtube.com/watch?v=abcdefghijk"
    assert "適不適合我們" in parts[1]["text"]
    assert seen["url"].endswith("gemini-9.0-flash:generateContent") and seen["key"] == FAKE_KEY


def test_no_key():
    with pytest.raises(yt_digest.YTError, match="GEMINI_API_KEY"):
        yt_digest.digest("https://youtu.be/abcdefghijk", None)


def _err(code, message):
    return urllib.error.HTTPError("u", code, "e", {}, io.BytesIO(json.dumps({"error": {"message": message}}).encode()))


@pytest.mark.parametrize("code,message,expect", [
    (429, "quota", "8 小時"),
    (403, "API key not valid " + FAKE_KEY, "金鑰無效"),
    (400, "Video is private or not available", "公開影片"),
])
def test_errors_are_chinese_and_hide_key(code, message, expect):
    def http(method, url, key, body=None):
        if method == "GET":
            return MODELS
        raise _err(code, message)

    with pytest.raises(yt_digest.YTError) as info:
        yt_digest.digest("https://youtu.be/abcdefghijk", FAKE_KEY, http)
    assert expect in str(info.value) and "AIza" not in str(info.value)


def test_empty_reply_says_why():
    def http(method, url, key, body=None):
        return MODELS if method == "GET" else {"candidates": [{"finishReason": "SAFETY"}]}

    with pytest.raises(yt_digest.YTError, match="SAFETY"):
        yt_digest.digest("https://youtu.be/abcdefghijk", FAKE_KEY, http)


def test_save_note(tmp_path):
    path = yt_digest.save_note("https://www.youtube.com/watch?v=abcdefghijk", "abcdefghijk", "重點內容", "gemini-9.0-flash",
                               str(tmp_path))
    content = open(path, encoding="utf-8").read()
    assert path.endswith("_abcdefghijk.md") and "重點內容" in content and "abcdefghijk" in content
